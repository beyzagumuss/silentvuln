from ticketing.models import TicketStatus
from ticketing.templating import render, unknown_placeholders


def apply(client, headers, ticket, macro):
    return client.post(f"/api/v1/tickets/{ticket.id}/macros/{macro.id}", headers=headers)


def test_render_only_substitutes_known_values():
    template = "Hi {{ requester.name }}, ticket #{{ticket.id}} {{ ticket.secret }} {0} {name}"

    out = render(template, {"requester.name": "Sam", "ticket.id": "7"})

    assert out == "Hi Sam, ticket #7 {{ ticket.secret }} {0} {name}"
    assert unknown_placeholders(template) == {"ticket.secret"}


def test_admin_creates_macro(client, desk, login, make_tag):
    make_tag("needs-info")
    headers = login(desk["admin"])

    resp = client.post(
        "/api/v1/macros",
        headers=headers,
        json={
            "title": "Ask for logs",
            "comment_body": "Hi {{requester.name}}, could you send us the app logs?",
            "set_status": "pending",
            "add_tags": ["needs-info"],
        },
    )

    assert resp.status_code == 201, resp.text
    assert resp.json()["usage_count"] == 0
    assert resp.json()["add_tags"] == ["needs-info"]


def test_macro_validation(client, desk, login):
    headers = login(desk["admin"])

    def create(**body):
        return client.post("/api/v1/macros", headers=headers, json={"title": "M", **body})

    assert create().status_code == 422
    assert create(comment_body="Hello {{user.password_hash}}").status_code == 422
    assert create(add_tags=["missing"]).status_code == 422
    assert create(set_status="closed").status_code == 201
    assert create(set_status="open").status_code == 409


def test_only_admin_manages_macros(client, desk, login, make_macro):
    macro = make_macro(set_status=TicketStatus.PENDING)
    agent = login(desk["agent"])

    assert (
        client.post(
            "/api/v1/macros", headers=agent, json={"title": "x", "set_status": "open"}
        ).status_code
        == 403
    )
    assert (
        client.patch(f"/api/v1/macros/{macro.id}", headers=agent, json={"title": "y"}).status_code
        == 403
    )
    assert client.delete(f"/api/v1/macros/{macro.id}", headers=agent).status_code == 403
    assert client.get("/api/v1/macros", headers=login(desk["customer"])).status_code == 403


def test_inactive_macros_hidden_from_agents(client, desk, login, make_macro):
    make_macro("Active", set_status=TicketStatus.PENDING)
    make_macro("Retired", set_status=TicketStatus.PENDING, is_active=False)

    agent_view = client.get("/api/v1/macros?include_inactive=true", headers=login(desk["agent"]))
    admin_view = client.get("/api/v1/macros?include_inactive=true", headers=login(desk["admin"]))

    assert [m["title"] for m in agent_view.json()] == ["Active"]
    assert [m["title"] for m in admin_view.json()] == ["Active", "Retired"]


def test_apply_macro_runs_all_actions(client, desk, login, make_ticket, make_macro, make_tag):
    make_tag("needs-info")
    make_tag("mobile")
    ticket = make_ticket(desk["customer"], subject="App crashes")
    agent = login(desk["agent"])
    client.put(f"/api/v1/tickets/{ticket.id}/tags", headers=agent, json={"names": ["mobile"]})
    macro = make_macro(
        comment_body="Hi {{requester.name}}, about #{{ticket.id}} ({{ticket.subject}}): "
        "please send logs. - {{agent.name}}, {{organization.name}} support",
        set_priority="high",
        add_tags=["needs-info"],
    )

    resp = apply(client, agent, ticket, macro)

    assert resp.status_code == 200, resp.text
    body = resp.json()
    assert body["comment"]["body"] == (
        f"Hi Customer User, about #{ticket.id} (App crashes): "
        "please send logs. - Agent User, Northwind Traders support"
    )
    assert body["ticket"]["status"] == "pending"
    assert body["ticket"]["priority"] == "high"
    assert body["ticket"]["tags"] == ["mobile", "needs-info"]
    assert body["ticket"]["first_responded_at"] is not None


def test_explicit_status_wins_over_reply_transition(client, desk, login, make_ticket, make_macro):
    ticket = make_ticket(desk["customer"])
    macro = make_macro(comment_body="Fixed in 4.2, closing.", set_status="resolved")

    body = apply(client, login(desk["agent"]), ticket, macro).json()

    assert body["ticket"]["status"] == "resolved"
    assert body["ticket"]["resolved_at"] is not None


def test_internal_macro_comment_hidden_from_customer(client, desk, login, make_ticket, make_macro):
    ticket = make_ticket(desk["customer"])
    macro = make_macro(comment_body="Escalated to tier 2", comment_is_internal=True)

    apply(client, login(desk["agent"]), ticket, macro)

    comments = client.get(
        f"/api/v1/tickets/{ticket.id}/comments", headers=login(desk["customer"])
    ).json()
    assert comments == []


def test_apply_counts_usage_and_is_audited(client, desk, login, make_ticket, make_macro, db):
    ticket = make_ticket(desk["customer"])
    macro = make_macro(set_priority="urgent")
    agent = login(desk["agent"])

    apply(client, agent, ticket, macro)
    history = client.get(f"/api/v1/tickets/{ticket.id}/history", headers=agent).json()

    db.expire_all()
    assert db.get(type(macro), macro.id).usage_count == 1
    assert history[-1]["action"] == "macro.applied"
    assert history[-1]["details"]["changes"] == {"priority": ["normal", "urgent"]}


def test_failed_apply_changes_nothing(client, desk, login, make_ticket, make_macro, db):
    ticket = make_ticket(desk["customer"], status=TicketStatus.RESOLVED)
    macro = make_macro(comment_body="Following up", set_status="pending")

    resp = apply(client, login(desk["agent"]), ticket, macro)

    assert resp.status_code == 409
    db.expire_all()
    assert db.get(type(ticket), ticket.id).status == TicketStatus.RESOLVED
    assert (
        client.get(f"/api/v1/tickets/{ticket.id}/comments", headers=login(desk["agent"])).json()
        == []
    )
    assert db.get(type(macro), macro.id).usage_count == 0


def test_cannot_apply_to_closed_or_foreign_or_inactive(
    client, desk, login, make_ticket, make_macro
):
    closed = make_ticket(desk["customer"], status=TicketStatus.CLOSED)
    open_ticket = make_ticket(desk["customer"])
    active = make_macro("Active", set_priority="low")
    retired = make_macro("Retired", set_priority="low", is_active=False)
    agent = login(desk["agent"])

    assert apply(client, agent, closed, active).status_code == 409
    assert apply(client, agent, open_ticket, retired).status_code == 404
    assert apply(client, login(desk["customer"]), open_ticket, active).status_code == 403


def test_macro_with_deleted_tag_fails_cleanly(
    client, desk, login, make_ticket, make_macro, make_tag
):
    tag = make_tag("legacy")
    ticket = make_ticket(desk["customer"])
    macro = make_macro(add_tags=["legacy"])
    admin = login(desk["admin"])
    client.delete(f"/api/v1/tags/{tag.id}", headers=admin)

    resp = apply(client, login(desk["agent"]), ticket, macro)

    assert resp.status_code == 422
    assert "legacy" in resp.json()["detail"]


def test_update_and_delete_macro(client, desk, login, make_macro):
    macro = make_macro(set_priority="low", description="old")
    headers = login(desk["admin"])

    updated = client.patch(
        f"/api/v1/macros/{macro.id}",
        headers=headers,
        json={"description": None, "is_active": False, "title": "  Lower priority "},
    )
    emptied = client.patch(
        f"/api/v1/macros/{macro.id}", headers=headers, json={"set_priority": None}
    )

    assert updated.status_code == 200
    assert updated.json()["description"] is None
    assert updated.json()["is_active"] is False
    assert updated.json()["title"] == "Lower priority"
    assert emptied.status_code == 422
    assert client.delete(f"/api/v1/macros/{macro.id}", headers=headers).status_code == 204
    assert client.get(f"/api/v1/macros/{macro.id}", headers=headers).status_code == 404
