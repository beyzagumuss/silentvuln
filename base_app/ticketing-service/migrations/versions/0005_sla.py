"""sla policies and ticket due dates

Revision ID: 0005
Revises: 0004
Create Date: 2026-07-21

"""

from datetime import datetime, timezone

import sqlalchemy as sa
from alembic import op

revision = "0005"
down_revision = "0004"
branch_labels = None
depends_on = None

DEFAULTS = [
    ("urgent", 60, 240),
    ("high", 240, 1440),
    ("normal", 480, 4320),
    ("low", 1440, 7200),
]


def upgrade() -> None:
    policies = op.create_table(
        "sla_policies",
        sa.Column("id", sa.Integer(), primary_key=True),
        sa.Column("priority", sa.String(20), nullable=False, unique=True),
        sa.Column("first_response_minutes", sa.Integer(), nullable=False),
        sa.Column("resolution_minutes", sa.Integer(), nullable=False),
        sa.Column("updated_at", sa.DateTime(timezone=True), nullable=False),
    )
    now = datetime.now(timezone.utc)
    op.bulk_insert(
        policies,
        [
            {
                "priority": priority,
                "first_response_minutes": first_response,
                "resolution_minutes": resolution,
                "updated_at": now,
            }
            for priority, first_response, resolution in DEFAULTS
        ],
    )
    with op.batch_alter_table("tickets") as batch:
        batch.add_column(sa.Column("first_response_due_at", sa.DateTime(timezone=True)))
        batch.add_column(sa.Column("resolution_due_at", sa.DateTime(timezone=True)))
        batch.add_column(sa.Column("first_responded_at", sa.DateTime(timezone=True)))
        batch.add_column(sa.Column("resolved_at", sa.DateTime(timezone=True)))


def downgrade() -> None:
    with op.batch_alter_table("tickets") as batch:
        batch.drop_column("resolved_at")
        batch.drop_column("first_responded_at")
        batch.drop_column("resolution_due_at")
        batch.drop_column("first_response_due_at")
    op.drop_table("sla_policies")
