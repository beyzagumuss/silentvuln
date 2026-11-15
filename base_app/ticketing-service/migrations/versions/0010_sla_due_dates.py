"""store SLA due dates on tickets

Revision ID: 0010
Revises: 0009
Create Date: 2026-08-19

"""

from datetime import datetime, timedelta, timezone

import sqlalchemy as sa
from alembic import op

revision = "0010"
down_revision = "0009"
branch_labels = None
depends_on = None


def _as_utc(value):
    if value is None:
        return None
    if isinstance(value, str):
        value = datetime.fromisoformat(value)
    if value.tzinfo is None:
        return value.replace(tzinfo=timezone.utc)
    return value.astimezone(timezone.utc)


def upgrade() -> None:
    with op.batch_alter_table("tickets") as batch:
        batch.add_column(sa.Column("first_response_due_at", sa.DateTime(timezone=True)))
        batch.add_column(sa.Column("resolution_due_at", sa.DateTime(timezone=True)))
        batch.add_column(sa.Column("first_responded_at", sa.DateTime(timezone=True)))
        batch.add_column(sa.Column("resolved_at", sa.DateTime(timezone=True)))

    # Backfill with the same numbers the API used to compute on the fly.
    conn = op.get_bind()
    policies = {
        priority: (first_response, resolution)
        for priority, first_response, resolution in conn.execute(
            sa.text("SELECT priority, first_response_minutes, resolution_minutes FROM sla_policies")
        )
    }
    first_replies = dict(
        conn.execute(
            sa.text(
                "SELECT c.ticket_id, MIN(c.created_at) FROM comments c "
                "JOIN users u ON u.id = c.author_id "
                "WHERE c.is_internal = 0 AND u.role IN ('agent', 'admin') "
                "GROUP BY c.ticket_id"
            )
        ).all()
    )
    tickets = conn.execute(
        sa.text("SELECT id, priority, status, created_at, updated_at FROM tickets")
    ).all()
    update = sa.text(
        "UPDATE tickets SET first_response_due_at = :fr_due, "
        "resolution_due_at = :res_due, first_responded_at = :responded, "
        "resolved_at = :resolved WHERE id = :id"
    ).bindparams(
        *(
            sa.bindparam(name, type_=sa.DateTime(timezone=True))
            for name in ("fr_due", "res_due", "responded", "resolved")
        )
    )
    for ticket_id, priority, status, created_at, updated_at in tickets:
        created = _as_utc(created_at)
        targets = policies.get(priority)
        conn.execute(
            update,
            {
                "id": ticket_id,
                "fr_due": created + timedelta(minutes=targets[0]) if targets else None,
                "res_due": created + timedelta(minutes=targets[1]) if targets else None,
                "responded": _as_utc(first_replies.get(ticket_id)),
                "resolved": _as_utc(updated_at) if status in ("resolved", "closed") else None,
            },
        )


def downgrade() -> None:
    with op.batch_alter_table("tickets") as batch:
        batch.drop_column("resolved_at")
        batch.drop_column("first_responded_at")
        batch.drop_column("resolution_due_at")
        batch.drop_column("first_response_due_at")
