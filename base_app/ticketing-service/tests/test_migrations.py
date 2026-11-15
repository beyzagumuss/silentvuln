from pathlib import Path

from alembic import command
from alembic.config import Config
from sqlalchemy import create_engine, inspect

from ticketing.models import Base

ROOT = Path(__file__).resolve().parents[1]


def test_migrations_match_models(tmp_path):
    url = f"sqlite:///{tmp_path / 'migrated.db'}"
    cfg = Config(str(ROOT / "alembic.ini"))
    cfg.set_main_option("script_location", str(ROOT / "migrations"))
    cfg.set_main_option("sqlalchemy.url", url)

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
    cfg = Config(str(ROOT / "alembic.ini"))
    cfg.set_main_option("script_location", str(ROOT / "migrations"))
    cfg.set_main_option("sqlalchemy.url", url)
    command.upgrade(cfg, "head")

    with create_engine(url).connect() as conn:
        rows = conn.exec_driver_sql(
            "SELECT priority, first_response_minutes, resolution_minutes FROM sla_policies"
        ).all()

    assert {r[0]: (r[1], r[2]) for r in rows} == {p.value: t for p, t in DEFAULT_TARGETS.items()}
