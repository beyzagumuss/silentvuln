"""ticket watchers

Revision ID: 0007
Revises: 0006
Create Date: 2026-08-12

"""

from datetime import datetime, timezone

import sqlalchemy as sa
from alembic import op

revision = "0007"
down_revision = "0006"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.create_table(
        "ticket_watchers",
        sa.Column(
            "ticket_id",
            sa.Integer(),
            sa.ForeignKey("tickets.id", ondelete="CASCADE"),
            primary_key=True,
        ),
        sa.Column("user_id", sa.Integer(), sa.ForeignKey("users.id"), primary_key=True),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
    )
    op.create_index("ix_ticket_watchers_user_id", "ticket_watchers", ["user_id"])

    # Backfill: existing requesters and assignees start out as watchers.
    conn = op.get_bind()
    now = datetime.now(timezone.utc)
    rows = conn.execute(sa.text("SELECT id, requester_id, assignee_id FROM tickets")).all()
    watchers = {
        (ticket_id, user_id)
        for ticket_id, requester_id, assignee_id in rows
        for user_id in (requester_id, assignee_id)
        if user_id is not None
    }
    if watchers:
        table = sa.table(
            "ticket_watchers",
            sa.column("ticket_id", sa.Integer()),
            sa.column("user_id", sa.Integer()),
            sa.column("created_at", sa.DateTime(timezone=True)),
        )
        op.bulk_insert(
            table,
            [{"ticket_id": t, "user_id": u, "created_at": now} for t, u in sorted(watchers)],
        )


def downgrade() -> None:
    op.drop_index("ix_ticket_watchers_user_id", table_name="ticket_watchers")
    op.drop_table("ticket_watchers")
