"""Query logs: Claude tokens used and what they cost.

Totals over the query's Claude calls (HyDE and the answer). Nullable: older rows
have none.

Revision ID: 0005
Revises: 0004
Create Date: 2026-12-22
"""
from typing import Sequence, Union

import sqlalchemy as sa
from alembic import op

revision: str = "0005"
down_revision: Union[str, Sequence[str], None] = "0004"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    op.add_column("query_logs", sa.Column("input_tokens", sa.Integer(), nullable=True))
    op.add_column("query_logs", sa.Column("output_tokens", sa.Integer(), nullable=True))
    op.add_column("query_logs", sa.Column("cost_usd", sa.Numeric(10, 6), nullable=True))


def downgrade() -> None:
    op.drop_column("query_logs", "cost_usd")
    op.drop_column("query_logs", "output_tokens")
    op.drop_column("query_logs", "input_tokens")
