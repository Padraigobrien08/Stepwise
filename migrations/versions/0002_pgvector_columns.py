"""Vector columns: step embeddings and tutorial centroids move into Postgres.

Nullable so the migration runs on a database that already has rows; existing
vectors are copied in from Chroma by scripts/chroma_to_pgvector.py. The
dimension is written out rather than imported: a migration records the schema
as it was, and must not change if the app's constant does.

pgvector is not a trusted extension, so CREATE EXTENSION needs a superuser.
docker-compose and CI connect as one; on a managed host the extension may have
to be enabled by the host first.

Revision ID: 0002
Revises: 0001
Create Date: 2026-12-18
"""
from typing import Sequence, Union

import sqlalchemy as sa
from alembic import op
from pgvector.sqlalchemy import Vector

revision: str = "0002"
down_revision: Union[str, Sequence[str], None] = "0001"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    op.execute("CREATE EXTENSION IF NOT EXISTS vector")
    op.add_column("steps", sa.Column("embedding", Vector(896), nullable=True))
    op.add_column("tutorials", sa.Column("centroid", Vector(896), nullable=True))


def downgrade() -> None:
    op.drop_column("tutorials", "centroid")
    op.drop_column("steps", "embedding")
    op.execute("DROP EXTENSION IF EXISTS vector")
