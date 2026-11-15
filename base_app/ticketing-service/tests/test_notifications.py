from datetime import datetime, timedelta, timezone

import pytest
from sqlalchemy import select

from ticketing.models import Notification, NotificationStatus, Role, TicketStatus, User
from ticketing.worker import process_due, retry_delay


def queued(db, **filters):
    db.expire_all()
    stmt = select(Notification).order_by(Notification.id)
    for name, value in filters.items():
        stmt = stmt.where(getattr(Notification, name) == value)
    return db.scalars(stmt).all()


def recipients(db, kind):
    return [n.recipient_id for n in queued(db, kind=kind)]


@pytest.fixture
def watched_ticket(client, desk, login, make_ticket):
    ticket = make_ticket(desk["customer"])
    agent = login(desk["agent"])
    url = f"/api/v1/tickets/{ticket.id}/watchers"
    for member in ("customer", "colleague", "agent"):
        client.post(url, headers=agent, json={"user_id": desk[member].id})
    return ticket


def test_customer_gets_receipt_for_new_ticket(client, desk, login, db):
    client.post(
        "/api/v1/tickets",
        headers=login(desk["customer"]),
        json={"subject": "Invoice missing", "body": "..."},
    )

    (receipt,) = queued(db, kind="ticket_received")
    assert receipt.recipient_id == desk["customer"].id
    assert receipt.subject.endswith("] Invoice missing")
    assert receipt.status == NotificationStatus.PENDING


def test_public_reply_goes_to_all_watchers_except_author(client, desk, login, watched_ticket, db):
    client.post(
        f"/api/v1/tickets/{watched_ticket.id}/comments",
        headers=login(desk["agent"]),
        json={"body": "Please try again now."},
    )

    assert recipients(db, "reply") == [desk["customer"].id, desk["colleague"].id]
    assert all("Please try again now." in n.body for n in queued(db, kind="reply"))


def test_internal_note_only_reaches_staff(client, desk, login, watched_ticket, make_user, db):
    other_agent = make_user(role=Role.AGENT)
    agent = login(desk["agent"])
    client.post(
        f"/api/v1/tickets/{watched_ticket.id}/watchers",
        headers=agent,
        json={"user_id": other_agent.id},
    )

    client.post(
        f"/api/v1/tickets/{watched_ticket.id}/comments",
        headers=agent,
        json={"body": "Customer is on legacy billing", "is_internal": True},
    )

    assert recipients(db, "internal_note") == [other_agent.id]
    customer_bodies = [n.body for n in queued(db, recipient_id=desk["customer"].id)]
    assert not any("legacy billing" in body for body in customer_bodies)


def test_internal_macro_note_only_reaches_staff(
    client, desk, login, watched_ticket, make_macro, db
):
    macro = make_macro(comment_body="Escalating to tier 2", comment_is_internal=True)

    client.post(
        f"/api/v1/tickets/{watched_ticket.id}/macros/{macro.id}", headers=login(desk["admin"])
    )

    assert set(recipients(db, "internal_note")) == {desk["agent"].id}


def test_inactive_watchers_are_skipped(client, desk, login, watched_ticket, db):
    db.get(User, desk["colleague"].id).is_active = False
    db.commit()

    client.post(
        f"/api/v1/tickets/{watched_ticket.id}/comments",
        headers=login(desk["agent"]),
        json={"body": "Done"},
    )

    assert recipients(db, "reply") == [desk["customer"].id]


def test_assignment_notifies_new_assignee_once(client, desk, login, make_ticket, make_user, db):
    ticket = make_ticket(desk["customer"])
    other_agent = make_user(role=Role.AGENT)
    agent = login(desk["agent"])
    url = f"/api/v1/tickets/{ticket.id}"

    client.patch(url, headers=agent, json={"assignee_id": other_agent.id})
    client.patch(url, headers=agent, json={"assignee_id": other_agent.id})
    client.patch(url, headers=agent, json={"assignee_id": desk["agent"].id})

    assert recipients(db, "assigned") == [other_agent.id]


def test_status_change_notifies_watchers(client, desk, login, watched_ticket, db):
    client.patch(
        f"/api/v1/tickets/{watched_ticket.id}",
        headers=login(desk["agent"]),
        json={"status": "resolved", "priority": "high"},
    )
    client.patch(
        f"/api/v1/tickets/{watched_ticket.id}",
        headers=login(desk["agent"]),
        json={"priority": "low"},
    )

    changes = queued(db, kind="status_changed")
    assert [n.recipient_id for n in changes] == [desk["customer"].id, desk["colleague"].id]
    assert "from open to resolved" in changes[0].body


def test_customer_close_notifies_staff(client, desk, login, watched_ticket, db):
    client.patch(
        f"/api/v1/tickets/{watched_ticket.id}",
        headers=login(desk["customer"]),
        json={"status": "closed"},
    )

    assert recipients(db, "status_changed") == [desk["colleague"].id, desk["agent"].id]


def test_rejected_change_queues_nothing(client, desk, login, make_ticket, db):
    ticket = make_ticket(desk["customer"], status=TicketStatus.CLOSED)

    client.post(
        f"/api/v1/tickets/{ticket.id}/comments",
        headers=login(desk["agent"]),
        json={"body": "hello"},
    )

    assert queued(db) == []


def test_users_only_see_their_own_notifications(client, desk, login, watched_ticket):
    client.post(
        f"/api/v1/tickets/{watched_ticket.id}/comments",
        headers=login(desk["agent"]),
        json={"body": "Update"},
    )

    mine = client.get("/api/v1/notifications", headers=login(desk["customer"])).json()
    outsider = client.get("/api/v1/notifications", headers=login(desk["outsider"])).json()

    assert [n["kind"] for n in mine] == ["reply"]
    assert outsider == []
    assert client.get("/api/v1/notifications").status_code == 401


def test_worker_delivers_due_notifications(app, client, desk, login, watched_ticket, db):
    client.post(
        f"/api/v1/tickets/{watched_ticket.id}/comments",
        headers=login(desk["agent"]),
        json={"body": "Update"},
    )
    delivered = []

    count = process_due(
        app.state.session_factory,
        lambda n, user: delivered.append((n.kind, user.id)),
        batch_size=10,
        max_attempts=3,
    )

    assert count == 2
    assert delivered == [("reply", desk["customer"].id), ("reply", desk["colleague"].id)]
    assert all(n.status == NotificationStatus.SENT and n.sent_at for n in queued(db))
    assert (
        process_due(app.state.session_factory, delivered.append, batch_size=10, max_attempts=3) == 0
    )


def test_worker_retries_with_backoff_then_gives_up(app, desk, db):
    now = datetime.now(timezone.utc)
    db.add(
        Notification(
            recipient_id=desk["agent"].id, kind="reply", subject="s", body="b", available_at=now
        )
    )
    db.commit()

    def broken(notification, user):
        raise ConnectionError("smtp down")

    process_due(app.state.session_factory, broken, batch_size=10, max_attempts=2, now=now)
    (first,) = queued(db)
    assert first.status == NotificationStatus.PENDING
    assert first.attempts == 1
    assert first.last_error == "ConnectionError: smtp down"

    early = process_due(app.state.session_factory, broken, batch_size=10, max_attempts=2, now=now)
    assert early == 0

    later = now + retry_delay(1) + timedelta(seconds=1)
    process_due(app.state.session_factory, broken, batch_size=10, max_attempts=2, now=later)
    (final,) = queued(db)
    assert final.status == NotificationStatus.FAILED
    assert final.attempts == 2


def test_one_failure_does_not_block_the_batch(app, desk, db):
    for recipient in (desk["agent"], desk["admin"]):
        db.add(Notification(recipient_id=recipient.id, kind="reply", subject="s", body="b"))
    db.commit()

    def flaky(notification, user):
        if user.id == desk["agent"].id:
            raise TimeoutError("slow")

    process_due(app.state.session_factory, flaky, batch_size=10, max_attempts=5)

    statuses = {n.recipient_id: n.status for n in queued(db)}
    assert statuses == {
        desk["agent"].id: NotificationStatus.PENDING,
        desk["admin"].id: NotificationStatus.SENT,
    }


def test_worker_skips_deactivated_recipients(app, desk, db):
    db.add(Notification(recipient_id=desk["agent"].id, kind="reply", subject="s", body="b"))
    db.get(User, desk["agent"].id).is_active = False
    db.commit()
    delivered = []

    process_due(app.state.session_factory, delivered.append, batch_size=10, max_attempts=5)

    assert delivered == []
    (n,) = queued(db)
    assert n.status == NotificationStatus.FAILED and n.last_error == "recipient is inactive"


def test_batch_size_is_respected(app, desk, db):
    for _ in range(3):
        db.add(Notification(recipient_id=desk["agent"].id, kind="reply", subject="s", body="b"))
    db.commit()

    first = process_due(app.state.session_factory, lambda n, u: None, batch_size=2, max_attempts=5)
    second = process_due(app.state.session_factory, lambda n, u: None, batch_size=2, max_attempts=5)

    assert (first, second) == (2, 1)


def test_retry_delay_is_capped():
    assert retry_delay(1) == timedelta(minutes=1)
    assert retry_delay(3) == timedelta(minutes=4)
    assert retry_delay(20) == timedelta(minutes=60)


def test_worker_once_from_cli(settings, app, desk, db, monkeypatch, caplog):
    from ticketing import worker

    db.add(Notification(recipient_id=desk["agent"].id, kind="reply", subject="s", body="b"))
    db.commit()
    monkeypatch.setattr(worker, "get_settings", lambda: settings)

    assert worker.main(["--once"]) == 0
    assert queued(db)[0].status == NotificationStatus.SENT
