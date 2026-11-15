from datetime import datetime, timedelta, timezone

from sqlalchemy import select

from tests.conftest import DEFAULT_PASSWORD
from ticketing.models import AuditEvent, TicketStatus


def events(db, **filters):
    db.expire_all()
    stmt = select(AuditEvent).order_by(AuditEvent.id)
    for name, value in filters.items():
        stmt = stmt.where(getattr(AuditEvent, name) == value)
    return db.scalars(stmt).all()


def test_login_logout_and_failed_login_are_recorded(client, desk, login, db):
    agent = desk["agent"]
    headers = login(agent)
    client.post("/api/v1/auth/logout", headers=headers)
    client.post("/api/v1/auth/login", json={"email": agent.email, "password": "wrong password"})

    actions = [e.action for e in events(db, entity_type="user", entity_id=agent.id)]

    assert actions == ["auth.login", "auth.logout", "auth.login_failed"]
    failed = events(db, action="auth.login_failed")[0]
    assert failed.actor_id is None
    assert "wrong password" not in repr(failed.details)


def test_unknown_email_login_is_not_recorded(client, db):
    client.post("/api/v1/auth/login", json={"email": "ghost@example.com", "password": "x" * 12})

    assert events(db) == []


def test_password_is_never_written_to_audit_log(client, desk, login, db):
    headers = login(desk["admin"])
    client.post(
        "/api/v1/users",
        headers=headers,
        json={
            "email": "new.agent@example.com",
            "display_name": "New Agent",
            "role": "agent",
            "password": "very secret passphrase",
        },
    )
    client.post(
        "/api/v1/auth/password",
        headers=headers,
        json={"current_password": DEFAULT_PASSWORD, "new_password": "another secret phrase"},
    )

    dumped = repr([(e.action, e.details) for e in events(db)])
    assert "very secret passphrase" not in dumped
    assert "another secret phrase" not in dumped
    assert "pbkdf2" not in dumped
    assert [e.action for e in events(db, action="user.created")] == ["user.created"]
    assert events(db, action="auth.password_changed")


def test_ticket_lifecycle_history(client, desk, login, make_tag):
    make_tag("billing")
    customer, agent = login(desk["customer"]), login(desk["agent"])
    ticket_id = client.post(
        "/api/v1/tickets", headers=customer, json={"subject": "Refund", "body": "Charged twice"}
    ).json()["id"]
    client.patch(
        f"/api/v1/tickets/{ticket_id}",
        headers=agent,
        json={"assignee_id": desk["agent"].id, "priority": "high"},
    )
    client.put(f"/api/v1/tickets/{ticket_id}/tags", headers=agent, json={"names": ["billing"]})
    client.post(f"/api/v1/tickets/{ticket_id}/comments", headers=agent, json={"body": "On it"})

    history = client.get(f"/api/v1/tickets/{ticket_id}/history", headers=agent).json()

    assert [h["action"] for h in history] == [
        "ticket.created",
        "ticket.updated",
        "ticket.tags_changed",
        "ticket.updated",
    ]
    assert history[0]["actor_id"] == desk["customer"].id
    assert history[1]["details"] == {
        "assignee_id": [None, desk["agent"].id],
        "priority": ["normal", "high"],
    }
    assert history[2]["details"] == {"tags": [[], ["billing"]]}
    assert history[3]["details"] == {"status": ["open", "pending"]}
    assert all(h["organization_id"] == desk["org"].id for h in history)


def test_noop_update_is_not_recorded(client, desk, login, make_ticket, db):
    ticket = make_ticket(desk["customer"], status=TicketStatus.PENDING)

    resp = client.patch(
        f"/api/v1/tickets/{ticket.id}", headers=login(desk["agent"]), json={"status": "pending"}
    )

    assert resp.status_code == 200
    assert events(db, entity_type="ticket") == []


def test_customer_close_is_recorded(client, desk, login, make_ticket, db):
    ticket = make_ticket(desk["customer"])

    client.patch(
        f"/api/v1/tickets/{ticket.id}", headers=login(desk["customer"]), json={"status": "closed"}
    )

    (event,) = events(db, entity_type="ticket", entity_id=ticket.id)
    assert event.details == {"status": ["open", "closed"]}
    assert event.actor_id == desk["customer"].id


def test_rejected_changes_leave_no_events(client, desk, login, make_ticket, db):
    ticket = make_ticket(desk["customer"], status=TicketStatus.CLOSED)
    agent = login(desk["agent"])
    login(desk["admin"])

    client.patch(f"/api/v1/tickets/{ticket.id}", headers=agent, json={"status": "pending"})
    client.post(f"/api/v1/tickets/{ticket.id}/comments", headers=agent, json={"body": "hi"})

    assert [e.action for e in events(db) if not e.action.startswith("auth.")] == []


def test_admin_actions_are_recorded(client, desk, login, db):
    headers = login(desk["admin"])
    org_id = client.post(
        "/api/v1/organizations", headers=headers, json={"name": "Fabrikam"}
    ).json()["id"]
    tag_id = client.post("/api/v1/tags", headers=headers, json={"name": "vip"}).json()["id"]
    client.delete(f"/api/v1/tags/{tag_id}", headers=headers)
    client.patch(f"/api/v1/users/{desk['agent'].id}", headers=headers, json={"is_active": False})

    org_event = events(db, action="organization.created")[0]
    assert org_event.entity_id == org_event.organization_id == org_id
    assert [e.details for e in events(db, entity_type="tag")] == [{"name": "vip"}] * 2
    assert events(db, action="user.updated")[0].details == {"is_active": [True, False]}


def test_audit_endpoint_is_admin_only(client, desk, login):
    assert client.get("/api/v1/audit-events", headers=login(desk["agent"])).status_code == 403
    assert client.get("/api/v1/audit-events", headers=login(desk["customer"])).status_code == 403
    assert client.get("/api/v1/audit-events").status_code == 401


def test_audit_endpoint_filters(client, desk, login, make_ticket):
    make_ticket(desk["customer"])
    login(desk["agent"])
    admin = login(desk["admin"])

    def query(params):
        return client.get(f"/api/v1/audit-events?{params}", headers=admin).json()

    assert query("action=auth.login")["total"] == 2
    assert query(f"actor_id={desk['agent'].id}")["total"] == 1
    assert query("entity_type=ticket")["total"] == 0
    assert query("limit=1")["items"][0]["action"] == "auth.login"
    assert query("limit=1")["items"][0]["actor_id"] == desk["admin"].id


def test_audit_endpoint_time_window(client, desk, login):
    admin = login(desk["admin"])
    now = datetime.now(timezone.utc)
    later = (now + timedelta(hours=1)).isoformat()
    earlier = (now - timedelta(hours=1)).isoformat()

    resp = client.get("/api/v1/audit-events", headers=admin, params={"since": earlier})
    future = client.get("/api/v1/audit-events", headers=admin, params={"since": later})

    assert resp.json()["total"] == 1
    assert future.json()["total"] == 0


def test_customers_cannot_read_ticket_history(client, desk, login, make_ticket):
    ticket = make_ticket(desk["customer"])

    resp = client.get(f"/api/v1/tickets/{ticket.id}/history", headers=login(desk["customer"]))

    assert resp.status_code == 403


def test_audit_window_accepts_any_utc_offset(client, desk, login):
    admin = login(desk["admin"])
    now = datetime.now(timezone.utc)
    istanbul = timezone(timedelta(hours=3))
    since_local = (now - timedelta(minutes=30)).astimezone(istanbul).isoformat()
    since_utc = (now - timedelta(minutes=30)).isoformat()

    local = client.get("/api/v1/audit-events", headers=admin, params={"since": since_local})
    utc = client.get("/api/v1/audit-events", headers=admin, params={"since": since_utc})

    assert local.json()["total"] == utc.json()["total"] == 1
