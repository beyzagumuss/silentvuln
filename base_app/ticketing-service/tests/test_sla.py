from datetime import datetime, timedelta, timezone

import pytest
from sqlalchemy import select

from ticketing.models import SlaPolicy, Ticket, TicketPriority, TicketStatus
from ticketing.sla import DEFAULT_TARGETS


def parse(value):
    parsed = datetime.fromisoformat(value)
    assert parsed.utcoffset() == timedelta(0)
    return parsed


@pytest.fixture
def open_ticket(client, desk, login):
    def _open(priority="normal"):
        resp = client.post(
            "/api/v1/tickets",
            headers=login(desk["agent"]),
            json={
                "subject": "Sync broken",
                "body": "Calendar sync stopped.",
                "priority": priority,
                "organization_id": desk["org"].id,
                "requester_id": desk["customer"].id,
            },
        )
        assert resp.status_code == 201, resp.text
        return resp.json()

    return _open


def test_new_ticket_gets_due_dates_from_policy(client, desk, login, open_ticket):
    ticket = open_ticket("urgent")

    created = parse(ticket["created_at"])
    first_response, resolution = DEFAULT_TARGETS[TicketPriority.URGENT]
    assert parse(ticket["first_response_due_at"]) - created == timedelta(minutes=first_response)
    assert parse(ticket["resolution_due_at"]) - created == timedelta(minutes=resolution)
    assert ticket["first_responded_at"] is None and ticket["resolved_at"] is None


def test_priority_change_recalculates_from_creation_time(client, desk, login, open_ticket):
    ticket = open_ticket("low")

    updated = client.patch(
        f"/api/v1/tickets/{ticket['id']}", headers=login(desk["agent"]), json={"priority": "high"}
    ).json()

    created = parse(updated["created_at"])
    first_response, _ = DEFAULT_TARGETS[TicketPriority.HIGH]
    assert parse(updated["first_response_due_at"]) - created == timedelta(minutes=first_response)


def test_first_public_staff_reply_counts_as_response(client, desk, login, open_ticket):
    ticket = open_ticket()
    agent = login(desk["agent"])
    url = f"/api/v1/tickets/{ticket['id']}"

    client.post(f"{url}/comments", headers=agent, json={"body": "note", "is_internal": True})
    assert client.get(url, headers=agent).json()["first_responded_at"] is None

    client.post(f"{url}/comments", headers=agent, json={"body": "Looking into it"})
    first = client.get(url, headers=agent).json()["first_responded_at"]
    assert first is not None

    client.post(f"{url}/comments", headers=login(desk["customer"]), json={"body": "thanks"})
    client.post(f"{url}/comments", headers=agent, json={"body": "Fixed now"})
    assert client.get(url, headers=agent).json()["first_responded_at"] == first


def test_customer_reply_is_not_a_first_response(client, desk, login, open_ticket):
    ticket = open_ticket()
    url = f"/api/v1/tickets/{ticket['id']}"

    client.post(f"{url}/comments", headers=login(desk["colleague"]), json={"body": "+1"})

    assert client.get(url, headers=login(desk["agent"])).json()["first_responded_at"] is None


def test_resolution_time_set_and_cleared_on_reopen(client, desk, login, open_ticket):
    ticket = open_ticket()
    agent = login(desk["agent"])
    url = f"/api/v1/tickets/{ticket['id']}"

    resolved = client.patch(url, headers=agent, json={"status": "resolved"}).json()
    assert resolved["resolved_at"] is not None

    closed = client.patch(url, headers=agent, json={"status": "closed"}).json()
    assert closed["resolved_at"] == resolved["resolved_at"]

    reopened = client.patch(url, headers=agent, json={"status": "open"}).json()
    assert reopened["resolved_at"] is None


def test_customer_reply_on_resolved_ticket_clears_resolution(client, desk, login, open_ticket):
    ticket = open_ticket()
    url = f"/api/v1/tickets/{ticket['id']}"
    client.patch(url, headers=login(desk["agent"]), json={"status": "resolved"})

    client.post(f"{url}/comments", headers=login(desk["customer"]), json={"body": "still broken"})

    body = client.get(url, headers=login(desk["agent"])).json()
    assert body["status"] == "open" and body["resolved_at"] is None


def test_customer_close_sets_resolution_time(client, desk, login, open_ticket):
    ticket = open_ticket()

    closed = client.patch(
        f"/api/v1/tickets/{ticket['id']}",
        headers=login(desk["customer"]),
        json={"status": "closed"},
    ).json()

    assert closed["resolved_at"] is not None


def test_overdue_filter(client, desk, login, make_ticket, db):
    now = datetime.now(timezone.utc)
    missed_response = make_ticket(desk["customer"], first_response_due_at=now - timedelta(hours=1))
    answered = make_ticket(
        desk["customer"],
        first_response_due_at=now - timedelta(hours=1),
        first_responded_at=now - timedelta(hours=2),
        resolution_due_at=now + timedelta(days=1),
    )
    missed_resolution = make_ticket(
        desk["customer"],
        first_responded_at=now - timedelta(hours=2),
        resolution_due_at=now - timedelta(minutes=5),
    )
    make_ticket(
        desk["customer"],
        status=TicketStatus.RESOLVED,
        resolution_due_at=now - timedelta(days=1),
    )
    on_track = make_ticket(desk["customer"], first_response_due_at=now + timedelta(hours=1))
    headers = login(desk["agent"])

    overdue = client.get("/api/v1/tickets?overdue=true", headers=headers).json()
    not_overdue = client.get("/api/v1/tickets?overdue=false", headers=headers).json()

    assert {t["id"] for t in overdue["items"]} == {missed_response.id, missed_resolution.id}
    assert {answered.id, on_track.id} <= {t["id"] for t in not_overdue["items"]}
    assert overdue["total"] + not_overdue["total"] == 5


def test_customers_only_see_their_own_overdue_tickets(client, desk, login, make_ticket):
    past = datetime.now(timezone.utc) - timedelta(hours=1)
    make_ticket(desk["outsider"], first_response_due_at=past)

    resp = client.get("/api/v1/tickets?overdue=true", headers=login(desk["customer"]))

    assert resp.json()["total"] == 0


def test_staff_list_policies_in_priority_order(client, desk, login, open_ticket):
    resp = client.get("/api/v1/sla-policies", headers=login(desk["agent"]))

    assert [p["priority"] for p in resp.json()] == ["low", "normal", "high", "urgent"]
    assert client.get("/api/v1/sla-policies", headers=login(desk["customer"])).status_code == 403


def test_admin_updates_policy_and_it_applies_to_new_tickets(client, desk, login, open_ticket, db):
    admin = login(desk["admin"])

    resp = client.put(
        "/api/v1/sla-policies/normal",
        headers=admin,
        json={"first_response_minutes": 30, "resolution_minutes": 600},
    )
    ticket = open_ticket()

    assert resp.status_code == 200
    created = parse(ticket["created_at"])
    assert parse(ticket["first_response_due_at"]) - created == timedelta(minutes=30)
    db.expire_all()
    policy = db.scalar(select(SlaPolicy).where(SlaPolicy.priority == TicketPriority.NORMAL))
    assert policy.resolution_minutes == 600


def test_policy_update_does_not_move_existing_tickets(client, desk, login, open_ticket, db):
    ticket = open_ticket()

    client.put(
        "/api/v1/sla-policies/normal",
        headers=login(desk["admin"]),
        json={"first_response_minutes": 5, "resolution_minutes": 10},
    )

    db.expire_all()
    stored = db.get(Ticket, ticket["id"])
    assert stored.first_response_due_at.isoformat()[:19] == ticket["first_response_due_at"][:19]


def test_policy_validation_and_permissions(client, desk, login, open_ticket):
    admin = login(desk["admin"])

    inverted = client.put(
        "/api/v1/sla-policies/high",
        headers=admin,
        json={"first_response_minutes": 120, "resolution_minutes": 60},
    )
    zero = client.put(
        "/api/v1/sla-policies/high",
        headers=admin,
        json={"first_response_minutes": 0, "resolution_minutes": 60},
    )
    unknown = client.put(
        "/api/v1/sla-policies/critical",
        headers=admin,
        json={"first_response_minutes": 1, "resolution_minutes": 60},
    )
    agent = client.put(
        "/api/v1/sla-policies/high",
        headers=login(desk["agent"]),
        json={"first_response_minutes": 1, "resolution_minutes": 60},
    )

    assert inverted.status_code == zero.status_code == unknown.status_code == 422
    assert agent.status_code == 403


def test_policy_change_is_audited(client, desk, login, open_ticket):
    admin = login(desk["admin"])
    client.put(
        "/api/v1/sla-policies/urgent",
        headers=admin,
        json={"first_response_minutes": 30, "resolution_minutes": 240},
    )

    events = client.get("/api/v1/audit-events?entity_type=sla_policy", headers=admin).json()

    assert events["total"] == 1
    assert events["items"][0]["details"] == {
        "priority": "urgent",
        "first_response_minutes": [60, 30],
    }
