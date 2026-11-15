"""fold the "new" ticket status into "open"

Revision ID: 0008
Revises: 0007
Create Date: 2026-08-07

"""

import sqlalchemy as sa
from alembic import op

revision = "0008"
down_revision = "0007"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.execute(sa.text("UPDATE tickets SET status = 'open' WHERE status = 'new'"))
    op.execute(sa.text("UPDATE macros SET set_status = 'open' WHERE set_status = 'new'"))


def downgrade() -> None:
    # Nothing to undo: "open" is a valid status in both versions.
    pass
