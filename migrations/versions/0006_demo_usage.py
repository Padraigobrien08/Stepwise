"""Demo usage: one row per question asked in the public demo.

Holds what each question reserved and, once finished, what it cost, keyed by a
hash of the visitor's IP address (stepwise/api/demo_limits.py). Rows older than
two days are deleted as new ones arrive.

Revision ID: 0006
Revises: 0005
Create Date: 2026-12-22
"""
from typing import Sequence, Union

import sqlalchemy as sa
from alembic import op

revision: str = "0006"
down_revision: Union[str, Sequence[str], None] = "0005"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    op.create_table(
        "demo_usage",
        sa.Column("id", sa.String(), nullable=False),
        sa.Column("client_key", sa.String(64), nullable=False),
        sa.Column("created_at", sa.DateTime(), nullable=False),
        sa.Column("reserved_usd", sa.Numeric(10, 6), nullable=False),
        sa.Column("cost_usd", sa.Numeric(10, 6), nullable=True),
        sa.PrimaryKeyConstraint("id"),
    )
    op.create_index("ix_demo_usage_client_created", "demo_usage", ["client_key", "created_at"])
    op.create_index("ix_demo_usage_created_at", "demo_usage", ["created_at"])


def downgrade() -> None:
    op.drop_index("ix_demo_usage_created_at", table_name="demo_usage")
    op.drop_index("ix_demo_usage_client_created", table_name="demo_usage")
    op.drop_table("demo_usage")
