from pathlib import Path

from alembic import command
from alembic.config import Config
from sqlalchemy import create_engine, inspect

from ticketing.models import Base

ROOT = Path(__file__).resolve().parents[1]


def _config(url: str) -> Config:
    cfg = Config(str(ROOT / "alembic.ini"))
    cfg.set_main_option("script_location", str(ROOT / "migrations"))
    cfg.set_main_option("sqlalchemy.url", url)
    return cfg


def _seed_tickets(conn) -> None:
    now = "2026-07-01 09:00:00.000000"
    conn.exec_driver_sql(
        "INSERT INTO organizations (id, name, plan, created_at) VALUES (1, 'Acme', 'pro', ?)",
        (now,),
    )
    conn.exec_driver_sql(
        "INSERT INTO users (id, organization_id, email, display_name, role, password_hash, "
        "is_active, created_at) VALUES "
        "(1, 1, 'c@acme.example', 'C', 'customer', 'x', 1, ?), "
        "(2, NULL, 'a@desk.example', 'A', 'agent', 'x', 1, ?)",
        (now, now),
    )
    conn.exec_driver_sql(
        "INSERT INTO tickets (id, organization_id, requester_id, subject, body, status, "
        "priority, created_at, updated_at, tags) VALUES "
        "(1, 1, 1, 's', 'b', 'new', 'high', ?, ?, 'Billing, vip,billing'), "
        "(2, 1, 1, 's', 'b', 'resolved', 'low', ?, '2026-07-02 10:00:00.000000', ''), "
        "(3, 1, 1, 's', 'b', 'open', 'normal', ?, ?, 'vip')",
        (now, now, now, now, now),
    )
    conn.exec_driver_sql(
        "INSERT INTO comments (ticket_id, author_id, body, is_internal, created_at) VALUES "
        "(1, 2, 'note', 1, '2026-07-01 09:05:00.000000'), "
        "(1, 2, 'hi', 0, '2026-07-01 09:30:00.000000'), "
        "(3, 1, 'me again', 0, '2026-07-01 09:10:00.000000')"
    )


def test_migrations_match_models(tmp_path):
    url = f"sqlite:///{tmp_path / 'migrated.db'}"
    cfg = _config(url)

    command.upgrade(cfg, "head")

    inspector = inspect(create_engine(url))
    for table in Base.metadata.sorted_tables:
        migrated = {c["name"] for c in inspector.get_columns(table.name)}
        assert migrated == {c.name for c in table.columns}, table.name

        migrated_indexes = {i["name"] for i in inspector.get_indexes(table.name)}
        assert migrated_indexes == {i.name for i in table.indexes}, table.name


def test_migrations_seed_default_sla_policies(tmp_path):
    from ticketing.sla import DEFAULT_TARGETS

    url = f"sqlite:///{tmp_path / 'seeded.db'}"
    command.upgrade(_config(url), "head")

    with create_engine(url).connect() as conn:
        rows = conn.exec_driver_sql(
            "SELECT priority, first_response_minutes, resolution_minutes FROM sla_policies"
        ).all()

    assert {r[0]: (r[1], r[2]) for r in rows} == {p.value: t for p, t in DEFAULT_TARGETS.items()}


def test_data_migrations_carry_existing_tickets(tmp_path):
    url = f"sqlite:///{tmp_path / 'data.db'}"
    cfg = _config(url)
    command.upgrade(cfg, "0005")
    engine = create_engine(url)
    with engine.begin() as conn:
        _seed_tickets(conn)

    command.upgrade(cfg, "head")

    with engine.connect() as conn:
        tags = conn.exec_driver_sql(
            "SELECT tt.ticket_id, t.name FROM ticket_tags tt JOIN tags t ON t.id = tt.tag_id "
            "ORDER BY tt.ticket_id, t.name"
        ).all()
        statuses = dict(conn.exec_driver_sql("SELECT id, status FROM tickets").all())
        sla = {
            row[0]: row[1:]
            for row in conn.exec_driver_sql(
                "SELECT id, first_response_due_at, first_responded_at, resolved_at FROM tickets"
            )
        }
        watchers = conn.exec_driver_sql(
            "SELECT ticket_id, user_id FROM ticket_watchers ORDER BY ticket_id"
        ).all()

    assert tags == [(1, "billing"), (1, "vip"), (3, "vip")]
    assert statuses == {1: "open", 2: "resolved", 3: "open"}
    assert sla[1][0].startswith("2026-07-01 13:00:00")
    assert sla[1][1].startswith("2026-07-01 09:30:00")
    assert sla[2][2].startswith("2026-07-02 10:00:00")
    assert sla[3][1] is None
    assert watchers == [(1, 1), (2, 1), (3, 1)]


def test_tags_migration_downgrades_to_text(tmp_path):
    url = f"sqlite:///{tmp_path / 'down.db'}"
    cfg = _config(url)
    command.upgrade(cfg, "0005")
    engine = create_engine(url)
    with engine.begin() as conn:
        _seed_tickets(conn)
    command.upgrade(cfg, "0006")

    command.downgrade(cfg, "0005")

    with engine.connect() as conn:
        rows = dict(conn.exec_driver_sql("SELECT id, tags FROM tickets").all())
    assert rows == {1: "billing,vip", 2: "", 3: "vip"}


def test_full_downgrade(tmp_path):
    url = f"sqlite:///{tmp_path / 'roundtrip.db'}"
    cfg = _config(url)
    command.upgrade(cfg, "head")
    command.downgrade(cfg, "base")

    assert inspect(create_engine(url)).get_table_names() == ["alembic_version"]
