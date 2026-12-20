"""Mark completed holdings snapshot cycles, including empty ones.

Revision ID: 3a2d954e6031
Revises: 7f3e1a2b4c5d
"""

from __future__ import annotations

import sqlalchemy as sa

from alembic import op

revision: str = "3a2d954e6031"
down_revision: str = "7f3e1a2b4c5d"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.create_table(
        "holdings_snapshot_cycles",
        sa.Column("id", sa.Integer(), autoincrement=True, nullable=False),
        sa.Column("cycle_id", sa.String(length=50), nullable=False),
        sa.Column(
            "completed_at", sa.DateTime(), server_default=sa.func.now(), nullable=False
        ),
        sa.PrimaryKeyConstraint("id"),
        sa.UniqueConstraint("cycle_id"),
    )


def downgrade() -> None:
    op.drop_table("holdings_snapshot_cycles")
