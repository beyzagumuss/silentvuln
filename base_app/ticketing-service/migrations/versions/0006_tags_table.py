"""move ticket tags into their own table

Revision ID: 0006
Revises: 0005
Create Date: 2026-07-29

"""

from datetime import datetime, timezone

import sqlalchemy as sa
from alembic import op

revision = "0006"
down_revision = "0005"
branch_labels = None
depends_on = None


def _split(raw: str) -> list[str]:
    names = []
    for part in (raw or "").split(","):
        name = part.strip().lower()
        if name and name not in names:
            names.append(name[:40])
    return names


def upgrade() -> None:
    tags = op.create_table(
        "tags",
        sa.Column("id", sa.Integer(), primary_key=True),
        sa.Column("name", sa.String(40), nullable=False, unique=True),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
    )
    ticket_tags = op.create_table(
        "ticket_tags",
        sa.Column(
            "ticket_id",
            sa.Integer(),
            sa.ForeignKey("tickets.id", ondelete="CASCADE"),
            primary_key=True,
        ),
        sa.Column(
            "tag_id", sa.Integer(), sa.ForeignKey("tags.id", ondelete="CASCADE"), primary_key=True
        ),
    )

    conn = op.get_bind()
    rows = conn.execute(sa.text("SELECT id, tags FROM tickets WHERE tags != ''")).all()
    per_ticket = {ticket_id: _split(raw) for ticket_id, raw in rows}
    names = sorted({name for ticket_names in per_ticket.values() for name in ticket_names})
    if names:
        now = datetime.now(timezone.utc)
        op.bulk_insert(tags, [{"name": name, "created_at": now} for name in names])
        ids = dict(conn.execute(sa.text("SELECT name, id FROM tags")).all())
        op.bulk_insert(
            ticket_tags,
            [
                {"ticket_id": ticket_id, "tag_id": ids[name]}
                for ticket_id, ticket_names in sorted(per_ticket.items())
                for name in ticket_names
            ],
        )

    with op.batch_alter_table("tickets") as batch:
        batch.drop_column("tags")


def downgrade() -> None:
    with op.batch_alter_table("tickets") as batch:
        batch.add_column(sa.Column("tags", sa.String(500), nullable=False, server_default=""))

    conn = op.get_bind()
    rows = conn.execute(
        sa.text(
            "SELECT tt.ticket_id, t.name FROM ticket_tags tt JOIN tags t ON t.id = tt.tag_id "
            "ORDER BY tt.ticket_id, t.name"
        )
    ).all()
    joined: dict[int, list[str]] = {}
    for ticket_id, name in rows:
        joined.setdefault(ticket_id, []).append(name)
    for ticket_id, names in joined.items():
        conn.execute(
            sa.text("UPDATE tickets SET tags = :tags WHERE id = :id"),
            {"tags": ",".join(names), "id": ticket_id},
        )

    op.drop_table("ticket_tags")
    op.drop_table("tags")
