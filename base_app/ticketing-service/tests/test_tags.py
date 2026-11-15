def test_admin_manages_tags(client, desk, login):
    headers = login(desk["admin"])

    created = client.post("/api/v1/tags", headers=headers, json={"name": "billing"})
    duplicate = client.post("/api/v1/tags", headers=headers, json={"name": "billing"})
    invalid = client.post("/api/v1/tags", headers=headers, json={"name": "Not A Tag"})

    assert created.status_code == 201
    assert duplicate.status_code == 409
    assert invalid.status_code == 422
    assert client.delete(f"/api/v1/tags/{created.json()['id']}", headers=headers).status_code == 204


def test_agents_list_but_cannot_create_tags(client, desk, login, make_tag):
    make_tag("vpn")
    headers = login(desk["agent"])

    assert [t["name"] for t in client.get("/api/v1/tags", headers=headers).json()] == ["vpn"]
    assert client.post("/api/v1/tags", headers=headers, json={"name": "x"}).status_code == 403
    assert client.get("/api/v1/tags", headers=login(desk["customer"])).status_code == 403


def test_agent_tags_ticket_and_filters_by_tag(client, desk, login, make_ticket, make_tag):
    make_tag("billing")
    make_tag("vpn")
    tagged = make_ticket(desk["customer"])
    make_ticket(desk["customer"])
    headers = login(desk["agent"])

    resp = client.put(
        f"/api/v1/tickets/{tagged.id}/tags",
        headers=headers,
        json={"names": ["vpn", "billing", "vpn"]},
    )

    assert resp.status_code == 200
    assert resp.json()["tags"] == ["billing", "vpn"]
    page = client.get("/api/v1/tickets?tag=vpn", headers=headers).json()
    assert [t["id"] for t in page["items"]] == [tagged.id]


def test_unknown_tags_rejected(client, desk, login, make_ticket):
    ticket = make_ticket(desk["customer"])

    resp = client.put(
        f"/api/v1/tickets/{ticket.id}/tags", headers=login(desk["agent"]), json={"names": ["nope"]}
    )

    assert resp.status_code == 422


def test_customers_cannot_tag(client, desk, login, make_ticket, make_tag):
    make_tag("vpn")
    ticket = make_ticket(desk["customer"])

    resp = client.put(
        f"/api/v1/tickets/{ticket.id}/tags",
        headers=login(desk["customer"]),
        json={"names": ["vpn"]},
    )

    assert resp.status_code == 403


def test_deleting_tag_detaches_it(client, desk, login, make_ticket, make_tag):
    tag = make_tag("legacy")
    ticket = make_ticket(desk["customer"])
    admin = login(desk["admin"])
    client.put(f"/api/v1/tickets/{ticket.id}/tags", headers=admin, json={"names": ["legacy"]})

    client.delete(f"/api/v1/tags/{tag.id}", headers=admin)

    assert client.get(f"/api/v1/tickets/{ticket.id}", headers=admin).json()["tags"] == []
