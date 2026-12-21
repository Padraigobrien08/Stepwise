"""Baseline schema: the tables the app had on SQLite, recreated on Postgres.

Also seeds the default library. Every library-scoped table has a foreign key to
``libraries``, which Postgres enforces (SQLite did not by default), so the row
must exist before anything is written with the default library_id.

Revision ID: 0001
Revises:
Create Date: 2026-12-16
"""
from typing import Sequence, Union

import sqlalchemy as sa
from alembic import op

revision: str = "0001"
down_revision: Union[str, Sequence[str], None] = None
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    op.create_table('libraries',
    sa.Column('id', sa.String(), nullable=False),
    sa.Column('name', sa.String(), nullable=False),
    sa.Column('created_at', sa.DateTime(), nullable=True),
    sa.PrimaryKeyConstraint('id')
    )
    op.create_table('feedback',
    sa.Column('id', sa.String(), nullable=False),
    sa.Column('library_id', sa.String(), nullable=True),
    sa.Column('query', sa.Text(), nullable=False),
    sa.Column('step_id', sa.String(), nullable=False),
    sa.Column('helpful', sa.Integer(), nullable=False),
    sa.Column('created_at', sa.DateTime(), nullable=True),
    sa.ForeignKeyConstraint(['library_id'], ['libraries.id'], ),
    sa.PrimaryKeyConstraint('id')
    )
    op.create_index(op.f('ix_feedback_library_id'), 'feedback', ['library_id'], unique=False)
    op.create_table('jobs',
    sa.Column('id', sa.String(), nullable=False),
    sa.Column('library_id', sa.String(), nullable=True),
    sa.Column('status', sa.String(), nullable=True),
    sa.Column('stage', sa.String(), nullable=True),
    sa.Column('segments_done', sa.Integer(), nullable=True),
    sa.Column('segments_total', sa.Integer(), nullable=True),
    sa.Column('tutorial_id', sa.String(), nullable=True),
    sa.Column('step_count', sa.Integer(), nullable=True),
    sa.Column('error', sa.Text(), nullable=True),
    sa.Column('source_type', sa.String(), nullable=True),
    sa.Column('source_url', sa.String(), nullable=True),
    sa.Column('title', sa.String(), nullable=True),
    sa.Column('created_at', sa.DateTime(), nullable=True),
    sa.Column('updated_at', sa.DateTime(), nullable=True),
    sa.Column('started_at', sa.DateTime(), nullable=True),
    sa.Column('completed_at', sa.DateTime(), nullable=True),
    sa.ForeignKeyConstraint(['library_id'], ['libraries.id'], ),
    sa.PrimaryKeyConstraint('id')
    )
    op.create_index(op.f('ix_jobs_library_id'), 'jobs', ['library_id'], unique=False)
    op.create_table('query_logs',
    sa.Column('id', sa.String(), nullable=False),
    sa.Column('library_id', sa.String(), nullable=True),
    sa.Column('query_text', sa.Text(), nullable=False),
    sa.Column('hypothetical_text', sa.Text(), nullable=True),
    sa.Column('tutorial_scoped', sa.String(), nullable=True),
    sa.Column('tutorial_ids_searched', sa.JSON(), nullable=True),
    sa.Column('steps_returned', sa.JSON(), nullable=True),
    sa.Column('answer_text', sa.Text(), nullable=True),
    sa.Column('history_length', sa.Integer(), nullable=True),
    sa.Column('latency_hyde_ms', sa.Integer(), nullable=True),
    sa.Column('latency_retrieval_ms', sa.Integer(), nullable=True),
    sa.Column('latency_synthesis_ms', sa.Integer(), nullable=True),
    sa.Column('total_latency_ms', sa.Integer(), nullable=True),
    sa.Column('created_at', sa.DateTime(), nullable=True),
    sa.ForeignKeyConstraint(['library_id'], ['libraries.id'], ),
    sa.PrimaryKeyConstraint('id')
    )
    op.create_index(op.f('ix_query_logs_library_id'), 'query_logs', ['library_id'], unique=False)
    op.create_table('tutorials',
    sa.Column('id', sa.String(), nullable=False),
    sa.Column('library_id', sa.String(), nullable=True),
    sa.Column('source_url', sa.String(), nullable=False),
    sa.Column('title', sa.String(), nullable=True),
    sa.Column('source_type', sa.String(), nullable=True),
    sa.Column('meta', sa.JSON(), nullable=True),
    sa.ForeignKeyConstraint(['library_id'], ['libraries.id'], ),
    sa.PrimaryKeyConstraint('id')
    )
    op.create_index(op.f('ix_tutorials_library_id'), 'tutorials', ['library_id'], unique=False)
    op.create_table('watchers',
    sa.Column('id', sa.String(), nullable=False),
    sa.Column('library_id', sa.String(), nullable=True),
    sa.Column('source_type', sa.String(), nullable=False),
    sa.Column('source_id', sa.String(), nullable=False),
    sa.Column('label', sa.String(), nullable=True),
    sa.Column('last_seen_at', sa.String(), nullable=True),
    sa.Column('last_item_id', sa.String(), nullable=True),
    sa.Column('config_json', sa.JSON(), nullable=True),
    sa.Column('active', sa.Boolean(), nullable=True),
    sa.Column('created_at', sa.DateTime(), nullable=True),
    sa.ForeignKeyConstraint(['library_id'], ['libraries.id'], ),
    sa.PrimaryKeyConstraint('id')
    )
    op.create_index(op.f('ix_watchers_library_id'), 'watchers', ['library_id'], unique=False)
    op.create_table('job_events',
    sa.Column('id', sa.Integer(), autoincrement=True, nullable=False),
    sa.Column('job_id', sa.String(), nullable=False),
    sa.Column('stage', sa.String(), nullable=True),
    sa.Column('level', sa.String(), nullable=False),
    sa.Column('message', sa.Text(), nullable=False),
    sa.Column('created_at', sa.DateTime(), nullable=True),
    sa.ForeignKeyConstraint(['job_id'], ['jobs.id'], ),
    sa.PrimaryKeyConstraint('id')
    )
    op.create_index(op.f('ix_job_events_job_id'), 'job_events', ['job_id'], unique=False)
    op.create_table('steps',
    sa.Column('id', sa.String(), nullable=False),
    sa.Column('library_id', sa.String(), nullable=True),
    sa.Column('tutorial_id', sa.String(), nullable=False),
    sa.Column('step_number', sa.Integer(), nullable=False),
    sa.Column('title', sa.String(), nullable=True),
    sa.Column('description', sa.Text(), nullable=True),
    sa.Column('action_type', sa.String(), nullable=True),
    sa.Column('visual_reference', sa.String(), nullable=True),
    sa.Column('timestamp_start', sa.Float(), nullable=True),
    sa.Column('timestamp_end', sa.Float(), nullable=True),
    sa.Column('transcript_source', sa.Text(), nullable=True),
    sa.Column('confidence_score', sa.Float(), nullable=True),
    sa.ForeignKeyConstraint(['library_id'], ['libraries.id'], ),
    sa.ForeignKeyConstraint(['tutorial_id'], ['tutorials.id'], ),
    sa.PrimaryKeyConstraint('id')
    )
    op.create_index(op.f('ix_steps_library_id'), 'steps', ['library_id'], unique=False)

    # Must match stepwise.models.DEFAULT_LIBRARY_ID.
    op.execute(
        "INSERT INTO libraries (id, name, created_at) "
        "VALUES ('local', 'Local', now() AT TIME ZONE 'UTC')"
    )


def downgrade() -> None:
    op.drop_index(op.f('ix_steps_library_id'), table_name='steps')
    op.drop_table('steps')
    op.drop_index(op.f('ix_job_events_job_id'), table_name='job_events')
    op.drop_table('job_events')
    op.drop_index(op.f('ix_watchers_library_id'), table_name='watchers')
    op.drop_table('watchers')
    op.drop_index(op.f('ix_tutorials_library_id'), table_name='tutorials')
    op.drop_table('tutorials')
    op.drop_index(op.f('ix_query_logs_library_id'), table_name='query_logs')
    op.drop_table('query_logs')
    op.drop_index(op.f('ix_jobs_library_id'), table_name='jobs')
    op.drop_table('jobs')
    op.drop_index(op.f('ix_feedback_library_id'), table_name='feedback')
    op.drop_table('feedback')
    op.drop_table('libraries')
