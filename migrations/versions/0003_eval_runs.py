"""Eval runs: each run of scripts/run_eval.py and how it scored every query.

Run-level metrics and config are JSONB because the metric set is not settled
yet; the per-case fields that comparing two runs needs (verdict, first hit
rank) are typed columns. A case is keyed by (run_id, case_id), where case_id is
the query's id in the dataset, so the same query can be matched across runs.

Revision ID: 0003
Revises: 0002
Create Date: 2026-12-19
"""
from typing import Sequence, Union

import sqlalchemy as sa
from alembic import op
from sqlalchemy.dialects.postgresql import JSONB

revision: str = "0003"
down_revision: Union[str, Sequence[str], None] = "0002"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    op.create_table(
        "eval_runs",
        sa.Column("id", sa.String(), nullable=False),
        sa.Column("library_id", sa.String(), nullable=True),
        sa.Column("created_at", sa.DateTime(), nullable=False),
        sa.Column("finished_at", sa.DateTime(), nullable=False),
        sa.Column("dataset_path", sa.String(), nullable=False),
        sa.Column("dataset_sha256", sa.String(length=64), nullable=False),
        sa.Column("git_sha", sa.String(), nullable=True),
        sa.Column("config", JSONB(), nullable=False),
        sa.Column("metrics", JSONB(), nullable=False),
        sa.ForeignKeyConstraint(["library_id"], ["libraries.id"]),
        sa.PrimaryKeyConstraint("id"),
    )
    op.create_index("ix_eval_runs_library_id", "eval_runs", ["library_id"])
    op.create_index("ix_eval_runs_created_at", "eval_runs", ["created_at"])
    op.create_table(
        "eval_case_results",
        sa.Column("run_id", sa.String(), nullable=False),
        sa.Column("case_id", sa.String(), nullable=False),
        sa.Column("query", sa.Text(), nullable=False),
        sa.Column("coverage", sa.String(), nullable=False),
        sa.Column("verdict", sa.String(), nullable=False),
        sa.Column("first_hit_rank", sa.Integer(), nullable=True),
        sa.Column("expected_video_ids", JSONB(), nullable=False),
        sa.Column("retrieved", JSONB(), nullable=False),
        sa.Column("error", sa.Text(), nullable=True),
        sa.CheckConstraint(
            "verdict IN ('PASS', 'PARTIAL', 'MISS', 'ERROR')", name="ck_eval_case_verdict"
        ),
        sa.ForeignKeyConstraint(["run_id"], ["eval_runs.id"], ondelete="CASCADE"),
        sa.PrimaryKeyConstraint("run_id", "case_id"),
    )


def downgrade() -> None:
    op.drop_table("eval_case_results")
    op.drop_index("ix_eval_runs_created_at", table_name="eval_runs")
    op.drop_index("ix_eval_runs_library_id", table_name="eval_runs")
    op.drop_table("eval_runs")
