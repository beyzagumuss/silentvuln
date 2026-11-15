from ticketing.models import Role, TicketPriority, TicketStatus


def test_customer_opens_ticket_for_own_org(client, desk, login):
    headers = login(desk["customer"])

    resp = client.post(
        "/api/v1/tickets",
        headers=headers,
        json={"subject": "  Cannot export invoices ", "body": "Export button spins forever."},
    )

    assert resp.status_code == 201, resp.text
    body = resp.json()
    assert body["subject"] == "Cannot export invoices"
    assert body["organization_id"] == desk["org"].id
    assert body["requester_id"] == desk["customer"].id
    assert body["status"] == "open" and body["priority"] == "normal"


def test_customer_cannot_open_ticket_for_another_org(client, desk, login):
    headers = login(desk["customer"])

    resp = client.post(
        "/api/v1/tickets",
        headers=headers,
        json={"subject": "x", "body": "y", "organization_id": desk["other_org"].id},
    )

    assert resp.status_code == 403


def test_agent_opens_ticket_on_behalf_of_customer(client, desk, login):
    headers = login(desk["agent"])

    resp = client.post(
        "/api/v1/tickets",
        headers=headers,
        json={
            "subject": "Phoned in: VPN down",
            "body": "Customer called the hotline.",
            "priority": "high",
            "organization_id": desk["org"].id,
            "requester_id": desk["customer"].id,
        },
    )

    assert resp.status_code == 201
    assert resp.json()["requester_id"] == desk["customer"].id


def test_agent_requester_must_belong_to_org(client, desk, login):
    headers = login(desk["agent"])

    missing = client.post("/api/v1/tickets", headers=headers, json={"subject": "x", "body": "y"})
    mismatched = client.post(
        "/api/v1/tickets",
        headers=headers,
        json={
            "subject": "x",
            "body": "y",
            "organization_id": desk["org"].id,
            "requester_id": desk["outsider"].id,
        },
    )

    assert missing.status_code == 422
    assert mismatched.status_code == 422


def test_ticket_visibility_is_scoped_to_org(client, desk, login, make_ticket):
    ticket = make_ticket(desk["customer"])

    assert (
        client.get(f"/api/v1/tickets/{ticket.id}", headers=login(desk["colleague"])).status_code
        == 200
    )
    assert (
        client.get(f"/api/v1/tickets/{ticket.id}", headers=login(desk["agent"])).status_code == 200
    )
    assert (
        client.get(f"/api/v1/tickets/{ticket.id}", headers=login(desk["outsider"])).status_code
        == 404
    )
    assert client.get("/api/v1/tickets/9999", headers=login(desk["agent"])).status_code == 404


def test_list_is_scoped_and_newest_first(client, desk, login, make_ticket):
    first = make_ticket(desk["customer"], subject="first")
    second = make_ticket(desk["colleague"], subject="second")
    make_ticket(desk["outsider"], subject="elsewhere")

    customer_view = client.get("/api/v1/tickets", headers=login(desk["customer"])).json()
    agent_view = client.get("/api/v1/tickets", headers=login(desk["agent"])).json()

    assert [t["id"] for t in customer_view["items"]] == [second.id, first.id]
    assert customer_view["total"] == 2
    assert agent_view["total"] == 3


def test_customer_cannot_widen_list_with_org_filter(client, desk, login, make_ticket):
    make_ticket(desk["outsider"])

    resp = client.get(
        f"/api/v1/tickets?organization_id={desk['other_org'].id}", headers=login(desk["customer"])
    )

    assert resp.json()["total"] == 0


def test_list_filters(client, desk, login, make_ticket):
    make_ticket(desk["customer"], priority=TicketPriority.URGENT)
    make_ticket(desk["customer"], status=TicketStatus.PENDING, assignee_id=desk["agent"].id)
    make_ticket(desk["outsider"])
    headers = login(desk["agent"])

    def total(query):
        return client.get(f"/api/v1/tickets?{query}", headers=headers).json()["total"]

    assert total("priority=urgent") == 1
    assert total("status=pending") == 1
    assert total(f"assignee_id={desk['agent'].id}") == 1
    assert total(f"organization_id={desk['other_org'].id}") == 1
    assert client.get("/api/v1/tickets?status=bogus", headers=headers).status_code == 422


def test_list_pagination(client, desk, login, make_ticket):
    for i in range(5):
        make_ticket(desk["customer"], subject=f"t{i}")
    headers = login(desk["agent"])

    page = client.get("/api/v1/tickets?limit=2&offset=2", headers=headers).json()

    assert page["total"] == 5
    assert [t["subject"] for t in page["items"]] == ["t2", "t1"]
    assert client.get("/api/v1/tickets?limit=500", headers=headers).status_code == 422


def test_agent_assigns_and_updates(client, desk, login, make_ticket):
    ticket = make_ticket(desk["customer"])
    headers = login(desk["agent"])

    resp = client.patch(
        f"/api/v1/tickets/{ticket.id}",
        headers=headers,
        json={"assignee_id": desk["agent"].id, "priority": "high", "status": "pending"},
    )

    assert resp.status_code == 200
    assert resp.json()["assignee_id"] == desk["agent"].id
    assert resp.json()["priority"] == "high"
    assert resp.json()["status"] == "pending"

    cleared = client.patch(
        f"/api/v1/tickets/{ticket.id}", headers=headers, json={"assignee_id": None}
    )
    assert cleared.json()["assignee_id"] is None


def test_cannot_assign_to_customer_or_inactive_staff(client, desk, login, make_ticket, make_user):
    ticket = make_ticket(desk["customer"])
    inactive = make_user(role=Role.AGENT, is_active=False)
    headers = login(desk["agent"])

    for assignee in (desk["customer"].id, inactive.id, 9999):
        resp = client.patch(
            f"/api/v1/tickets/{ticket.id}", headers=headers, json={"assignee_id": assignee}
        )
        assert resp.status_code == 422


def test_closed_ticket_can_only_be_reopened(client, desk, login, make_ticket):
    ticket = make_ticket(desk["customer"], status=TicketStatus.CLOSED)
    headers = login(desk["agent"])

    bad = client.patch(f"/api/v1/tickets/{ticket.id}", headers=headers, json={"status": "pending"})
    good = client.patch(f"/api/v1/tickets/{ticket.id}", headers=headers, json={"status": "open"})

    assert bad.status_code == 409
    assert good.status_code == 200 and good.json()["status"] == "open"


def test_customer_can_only_close(client, desk, login, make_ticket):
    ticket = make_ticket(desk["customer"])
    headers = login(desk["customer"])

    assert (
        client.patch(
            f"/api/v1/tickets/{ticket.id}", headers=headers, json={"priority": "urgent"}
        ).status_code
        == 403
    )
    closed = client.patch(
        f"/api/v1/tickets/{ticket.id}", headers=headers, json={"status": "closed"}
    )
    assert closed.status_code == 200 and closed.json()["status"] == "closed"
    again = client.patch(f"/api/v1/tickets/{ticket.id}", headers=headers, json={"status": "closed"})
    assert again.status_code == 409


def test_outsider_cannot_update(client, desk, login, make_ticket):
    ticket = make_ticket(desk["customer"])

    resp = client.patch(
        f"/api/v1/tickets/{ticket.id}", headers=login(desk["outsider"]), json={"status": "closed"}
    )

    assert resp.status_code == 404


def test_tickets_require_authentication(client):
    assert client.get("/api/v1/tickets").status_code == 401
    assert client.post("/api/v1/tickets", json={"subject": "x", "body": "y"}).status_code == 401


def test_customer_view_hides_internal_fields(client, desk, login, make_ticket, make_tag):
    make_tag("churn-risk")
    ticket = make_ticket(desk["customer"], assignee_id=desk["agent"].id)
    agent = login(desk["agent"])
    client.put(f"/api/v1/tickets/{ticket.id}/tags", headers=agent, json={"names": ["churn-risk"]})
    customer = login(desk["customer"])
    hidden = {
        "tags",
        "assignee_id",
        "first_response_due_at",
        "resolution_due_at",
        "first_responded_at",
    }

    single = client.get(f"/api/v1/tickets/{ticket.id}", headers=customer).json()
    listed = client.get("/api/v1/tickets", headers=customer).json()["items"][0]
    closed = client.patch(
        f"/api/v1/tickets/{ticket.id}", headers=customer, json={"status": "closed"}
    ).json()
    staff = client.get(f"/api/v1/tickets/{ticket.id}", headers=agent).json()

    for body in (single, listed, closed):
        assert hidden.isdisjoint(body), body
        assert "churn-risk" not in str(body)
    assert hidden <= set(staff)


def test_customer_cannot_choose_priority(client, desk, login):
    resp = client.post(
        "/api/v1/tickets",
        headers=login(desk["customer"]),
        json={"subject": "Everything is down", "body": "...", "priority": "urgent"},
    )

    assert resp.status_code == 403


def test_timestamps_are_returned_in_utc(client, desk, login, make_ticket):
    ticket = make_ticket(desk["customer"])

    body = client.get(f"/api/v1/tickets/{ticket.id}", headers=login(desk["agent"])).json()

    for field in ("created_at", "updated_at"):
        assert body[field].endswith("+00:00") or body[field].endswith("Z"), field
