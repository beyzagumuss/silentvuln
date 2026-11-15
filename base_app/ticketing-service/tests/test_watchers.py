from pathlib import Path

from alembic import command
from alembic.config import Config
from sqlalchemy import create_engine, text

from ticketing.models import Role

ROOT = Path(__file__).resolve().parents[1]


def watcher_ids(client, headers, ticket_id):
    resp = client.get(f"/api/v1/tickets/{ticket_id}/watchers", headers=headers)
    assert resp.status_code == 200, resp.text
    return {w["user_id"] for w in resp.json()}


def test_requester_watches_new_ticket(client, desk, login):
    headers = login(desk["customer"])
    ticket = client.post(
        "/api/v1/tickets", headers=headers, json={"subject": "Login loop", "body": "..."}
    ).json()

    assert watcher_ids(client, headers, ticket["id"]) == {desk["customer"].id}


def test_agent_creating_for_customer_watches_too(client, desk, login):
    agent = login(desk["agent"])
    ticket = client.post(
        "/api/v1/tickets",
        headers=agent,
        json={
            "subject": "Phoned in",
            "body": "...",
            "organization_id": desk["org"].id,
            "requester_id": desk["customer"].id,
        },
    ).json()

    assert watcher_ids(client, agent, ticket["id"]) == {desk["customer"].id, desk["agent"].id}


def test_assignee_and_replying_staff_become_watchers(client, desk, login, make_ticket, make_user):
    ticket = make_ticket(desk["customer"])
    other_agent = make_user(role=Role.AGENT)
    agent = login(desk["agent"])

    client.patch(
        f"/api/v1/tickets/{ticket.id}", headers=agent, json={"assignee_id": other_agent.id}
    )
    client.post(f"/api/v1/tickets/{ticket.id}/comments", headers=agent, json={"body": "hi"})
    client.post(
        f"/api/v1/tickets/{ticket.id}/comments",
        headers=login(desk["colleague"]),
        json={"body": "me too"},
    )

    assert watcher_ids(client, agent, ticket.id) == {other_agent.id, desk["agent"].id}


def test_customer_adds_colleague_but_not_outsider_or_staff(client, desk, login, make_ticket):
    ticket = make_ticket(desk["customer"])
    headers = login(desk["customer"])
    url = f"/api/v1/tickets/{ticket.id}/watchers"

    added = client.post(url, headers=headers, json={"user_id": desk["colleague"].id})
    again = client.post(url, headers=headers, json={"user_id": desk["colleague"].id})
    outsider = client.post(url, headers=headers, json={"user_id": desk["outsider"].id})
    staff = client.post(url, headers=headers, json={"user_id": desk["agent"].id})

    assert added.status_code == 201
    assert again.status_code == 200
    assert outsider.status_code == 422
    assert staff.status_code == 403


def test_staff_cannot_add_customer_from_another_org(client, desk, login, make_ticket):
    ticket = make_ticket(desk["customer"])

    resp = client.post(
        f"/api/v1/tickets/{ticket.id}/watchers",
        headers=login(desk["agent"]),
        json={"user_id": desk["outsider"].id},
    )

    assert resp.status_code == 422


def test_inactive_or_unknown_user_cannot_watch(client, desk, login, make_ticket, make_user):
    ticket = make_ticket(desk["customer"])
    gone = make_user(role=Role.AGENT, is_active=False)
    agent = login(desk["agent"])
    url = f"/api/v1/tickets/{ticket.id}/watchers"

    assert client.post(url, headers=agent, json={"user_id": gone.id}).status_code == 422
    assert client.post(url, headers=agent, json={"user_id": 9999}).status_code == 422


def test_customers_do_not_see_staff_watchers(client, desk, login, make_ticket):
    ticket = make_ticket(desk["customer"])
    agent = login(desk["agent"])
    client.post(
        f"/api/v1/tickets/{ticket.id}/watchers", headers=agent, json={"user_id": desk["agent"].id}
    )
    client.post(
        f"/api/v1/tickets/{ticket.id}/watchers",
        headers=agent,
        json={"user_id": desk["customer"].id},
    )

    customer_view = client.get(
        f"/api/v1/tickets/{ticket.id}/watchers", headers=login(desk["customer"])
    ).json()

    assert [w["user_id"] for w in customer_view] == [desk["customer"].id]
    assert customer_view[0]["is_staff"] is False


def test_outsider_cannot_see_or_join(client, desk, login, make_ticket):
    ticket = make_ticket(desk["customer"])
    headers = login(desk["outsider"])
    url = f"/api/v1/tickets/{ticket.id}/watchers"

    assert client.get(url, headers=headers).status_code == 404
    assert (
        client.post(url, headers=headers, json={"user_id": desk["outsider"].id}).status_code == 404
    )


def test_unwatch_rules(client, desk, login, make_ticket):
    ticket = make_ticket(desk["customer"])
    agent = login(desk["agent"])
    url = f"/api/v1/tickets/{ticket.id}/watchers"
    for member in ("customer", "colleague"):
        client.post(url, headers=agent, json={"user_id": desk[member].id})
    customer = login(desk["customer"])

    assert client.delete(f"{url}/{desk['colleague'].id}", headers=customer).status_code == 403
    assert client.delete(f"{url}/{desk['customer'].id}", headers=customer).status_code == 204
    assert client.delete(f"{url}/{desk['customer'].id}", headers=customer).status_code == 404
    assert client.delete(f"{url}/{desk['colleague'].id}", headers=agent).status_code == 204


def test_watching_filter(client, desk, login, make_ticket):
    watched = make_ticket(desk["customer"], subject="watched")
    make_ticket(desk["customer"], subject="not watched")
    agent = login(desk["agent"])
    client.post(
        f"/api/v1/tickets/{watched.id}/watchers", headers=agent, json={"user_id": desk["agent"].id}
    )

    mine = client.get("/api/v1/tickets?watching=true", headers=agent).json()
    others = client.get("/api/v1/tickets?watching=false", headers=agent).json()

    assert [t["subject"] for t in mine["items"]] == ["watched"]
    assert [t["subject"] for t in others["items"]] == ["not watched"]


def test_explicit_watch_changes_are_audited(client, desk, login, make_ticket):
    ticket = make_ticket(desk["customer"])
    agent = login(desk["agent"])
    url = f"/api/v1/tickets/{ticket.id}/watchers"
    client.post(url, headers=agent, json={"user_id": desk["colleague"].id})
    client.delete(f"{url}/{desk['colleague'].id}", headers=agent)

    actions = [
        h["action"]
        for h in client.get(f"/api/v1/tickets/{ticket.id}/history", headers=agent).json()
    ]

    assert actions == ["ticket.watcher_added", "ticket.watcher_removed"]


def test_migration_backfills_requesters_and_assignees(tmp_path):
    url = f"sqlite:///{tmp_path / 'backfill.db'}"
    cfg = Config(str(ROOT / "alembic.ini"))
    cfg.set_main_option("script_location", str(ROOT / "migrations"))
    cfg.set_main_option("sqlalchemy.url", url)
    command.upgrade(cfg, "0006")

    engine = create_engine(url)
    with engine.begin() as conn:
        conn.execute(text("INSERT INTO organizations VALUES (1, 'Acme', 'basic', '2026-01-01')"))
        for uid, role in ((1, "customer"), (2, "agent")):
            conn.execute(
                text(
                    "INSERT INTO users (id, organization_id, email, display_name, role, "
                    "password_hash, is_active, created_at) "
                    "VALUES (:id, :org, :email, 'U', :role, 'x', 1, '2026-01-01')"
                ),
                {
                    "id": uid,
                    "org": 1 if role == "customer" else None,
                    "email": f"{uid}@x.io",
                    "role": role,
                },
            )
        for tid, assignee in ((1, None), (2, 2)):
            conn.execute(
                text(
                    "INSERT INTO tickets (id, organization_id, requester_id, assignee_id, subject, "
                    "body, status, priority, created_at, updated_at) "
                    "VALUES (:id, 1, 1, :assignee, 's', 'b', 'open', 'normal', "
                    "'2026-01-01', '2026-01-01')"
                ),
                {"id": tid, "assignee": assignee},
            )

    command.upgrade(cfg, "head")

    with engine.connect() as conn:
        rows = set(conn.execute(text("SELECT ticket_id, user_id FROM ticket_watchers")).all())
    assert rows == {(1, 1), (2, 1), (2, 2)}
