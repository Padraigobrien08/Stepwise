from datetime import datetime, timezone
from enum import Enum
from typing import Optional

from pgvector.sqlalchemy import Vector
from pydantic import BaseModel, Field
from sqlalchemy import (
    JSON,
    Boolean,
    CheckConstraint,
    Column,
    DateTime,
    Float,
    ForeignKey,
    Index,
    Integer,
    Numeric,
    String,
    Text,
    create_engine,
)
from sqlalchemy.dialects.postgresql import JSONB
from sqlalchemy.orm import DeclarativeBase, relationship


class WatcherSourceType(str, Enum):
    """Valid watched-source types (also the keys of the watcher fetcher registry)."""
    youtube_channel = "youtube_channel"
    drive_folder = "drive_folder"
    notion_page = "notion_page"
    notion_database = "notion_database"


class Base(DeclarativeBase):
    pass


# Default library ("workspace") id. Mirrors settings.default_library_id but kept
# here as a literal so model defaults don't create a config import cycle.
DEFAULT_LIBRARY_ID = "local"


class LibraryDB(Base):
    """A library / workspace: an isolation boundary for a corpus."""
    __tablename__ = "libraries"

    id = Column(String, primary_key=True)
    name = Column(String, nullable=False)
    created_at = Column(DateTime, default=lambda: datetime.now(timezone.utc))


class TutorialDB(Base):
    __tablename__ = "tutorials"

    id = Column(String, primary_key=True)
    library_id = Column(
        String, ForeignKey("libraries.id"), default=DEFAULT_LIBRARY_ID, index=True
    )
    source_url = Column(String, nullable=False)
    title = Column(String)
    source_type = Column(String, default="youtube")
    meta = Column(JSON, default=dict)
    # Normalised mean of the step embeddings, for picking tutorials before steps.
    centroid = Column(Vector(896), nullable=True)
    steps = relationship("StepDB", back_populates="tutorial", cascade="all, delete-orphan")


class StepDB(Base):
    __tablename__ = "steps"

    id = Column(String, primary_key=True)
    library_id = Column(
        String, ForeignKey("libraries.id"), default=DEFAULT_LIBRARY_ID, index=True
    )
    tutorial_id = Column(String, ForeignKey("tutorials.id"), nullable=False)
    step_number = Column(Integer, nullable=False)
    title = Column(String)
    description = Column(Text)
    action_type = Column(String)  # click / configure / explain / navigate
    visual_reference = Column(String)  # path to frame image
    timestamp_start = Column(Float)
    timestamp_end = Column(Float)
    transcript_source = Column(Text)
    confidence_score = Column(Float)
    # Fused text+image embedding; 896 = indexer.FUSED_EMB_DIM (a test checks they match).
    embedding = Column(Vector(896), nullable=True)
    tutorial = relationship("TutorialDB", back_populates="steps")


class JobDB(Base):
    __tablename__ = "jobs"

    id = Column(String, primary_key=True)
    library_id = Column(
        String, ForeignKey("libraries.id"), default=DEFAULT_LIBRARY_ID, index=True
    )
    status = Column(String, default="pending")  # pending | running | done | error | cancelled
    stage = Column(String, nullable=True)        # downloading | aligning | structuring | indexing
    segments_done = Column(Integer, nullable=True)
    segments_total = Column(Integer, nullable=True)
    tutorial_id = Column(String, nullable=True)
    step_count = Column(Integer, nullable=True)
    error = Column(Text, nullable=True)
    # Source metadata — lets the detail view describe the job and lets retry
    # re-dispatch a job whose inputs are re-fetchable (currently YouTube only).
    source_type = Column(String, nullable=True)  # youtube | drive | notion | images
    source_url = Column(String, nullable=True)
    title = Column(String, nullable=True)
    created_at = Column(DateTime, default=lambda: datetime.now(timezone.utc))
    updated_at = Column(
        DateTime,
        default=lambda: datetime.now(timezone.utc),
        onupdate=lambda: datetime.now(timezone.utc),
    )
    started_at = Column(DateTime, nullable=True)    # set when the job starts running
    # set when status reaches done | error | cancelled
    completed_at = Column(DateTime, nullable=True)


class JobEventDB(Base):
    """Append-only log of notable events during an ingestion job."""
    __tablename__ = "job_events"

    id = Column(Integer, primary_key=True, autoincrement=True)
    job_id = Column(String, ForeignKey("jobs.id"), nullable=False, index=True)
    stage = Column(String, nullable=True)
    level = Column(String, nullable=False, default="info")  # info | warning | error
    message = Column(Text, nullable=False)
    created_at = Column(DateTime, default=lambda: datetime.now(timezone.utc))


class FeedbackDB(Base):
    __tablename__ = "feedback"

    id = Column(String, primary_key=True)
    library_id = Column(
        String, ForeignKey("libraries.id"), default=DEFAULT_LIBRARY_ID, index=True
    )
    query = Column(Text, nullable=False)
    step_id = Column(String, nullable=False)
    helpful = Column(Integer, nullable=False)  # 1 = helpful, -1 = not helpful
    created_at = Column(DateTime, default=lambda: datetime.now(timezone.utc))


class WatcherDB(Base):
    """Tracks a watched source (YouTube channel, Drive folder, Notion page/database)."""
    __tablename__ = "watchers"

    id = Column(String, primary_key=True)
    library_id = Column(
        String, ForeignKey("libraries.id"), default=DEFAULT_LIBRARY_ID, index=True
    )
    # youtube_channel | drive_folder | notion_page | notion_database
    source_type = Column(String, nullable=False)
    source_id = Column(String, nullable=False)     # channel_id, folder_id, page_id, database_id
    label = Column(String)
    last_seen_at = Column(String, nullable=True)   # ISO 8601 — last time we detected new content
    last_item_id = Column(String, nullable=True)   # last video/file/page ID we queued
    config_json = Column(JSON, default=dict)         # e.g. {"token_path": "...", "recursive": true}
    active = Column(Boolean, default=True)
    created_at = Column(DateTime, default=lambda: datetime.now(timezone.utc))


class QueryLogDB(Base):
    __tablename__ = "query_logs"

    id = Column(String, primary_key=True)
    library_id = Column(
        String, ForeignKey("libraries.id"), default=DEFAULT_LIBRARY_ID, index=True
    )
    query_text = Column(Text, nullable=False)
    hypothetical_text = Column(Text, nullable=True)   # HyDE output
    tutorial_scoped = Column(String, nullable=True)   # tutorial_id if user pinned one
    tutorial_ids_searched = Column(JSON, nullable=True)  # pre-filter result, None = all
    steps_returned = Column(JSON, nullable=True)      # [{step_id, distance, ce_score}]
    answer_text = Column(Text, nullable=True)
    history_length = Column(Integer, default=0)
    latency_hyde_ms = Column(Integer, nullable=True)
    latency_retrieval_ms = Column(Integer, nullable=True)
    latency_synthesis_ms = Column(Integer, nullable=True)
    total_latency_ms = Column(Integer, nullable=True)
    trace_id = Column(String(32), nullable=True)  # OpenTelemetry trace, if tracing was on
    input_tokens = Column(Integer, nullable=True)   # over the query's Claude calls
    output_tokens = Column(Integer, nullable=True)
    cost_usd = Column(Numeric(10, 6), nullable=True)
    created_at = Column(DateTime, default=lambda: datetime.now(timezone.utc))



class DemoUsageDB(Base):
    """One question asked in the public demo: what it reserved, then what it cost."""
    __tablename__ = "demo_usage"
    __table_args__ = (Index("ix_demo_usage_client_created", "client_key", "created_at"),)

    id = Column(String, primary_key=True)
    client_key = Column(String(64), nullable=False)   # SHA-256 of the visitor's IP
    created_at = Column(DateTime, nullable=False, index=True)
    reserved_usd = Column(Numeric(10, 6), nullable=False)
    cost_usd = Column(Numeric(10, 6), nullable=True)  # None until the answer finishes


class EvalRunDB(Base):
    """One run of scripts/run_eval.py over a query set, written when it finishes."""
    __tablename__ = "eval_runs"

    id = Column(String, primary_key=True)
    library_id = Column(
        String, ForeignKey("libraries.id"), default=DEFAULT_LIBRARY_ID, index=True
    )
    created_at = Column(DateTime, nullable=False, index=True)   # run started
    finished_at = Column(DateTime, nullable=False)
    dataset_path = Column(String, nullable=False)
    # Runs are only comparable case by case if they scored the same query file.
    dataset_sha256 = Column(String(64), nullable=False)
    git_sha = Column(String, nullable=True)       # None outside a git checkout
    config = Column(JSONB, nullable=False)        # transport, top_k, models, thresholds
    metrics = Column(JSONB, nullable=False)       # run_eval.compute_metrics output
    cases = relationship(
        "EvalCaseResultDB", back_populates="run", cascade="all, delete-orphan"
    )


class EvalCaseResultDB(Base):
    """How one query in a run was scored. case_id is the query's id in the dataset."""
    __tablename__ = "eval_case_results"
    __table_args__ = (
        CheckConstraint(
            "verdict IN ('PASS', 'PARTIAL', 'MISS', 'ERROR')", name="ck_eval_case_verdict"
        ),
    )

    run_id = Column(
        String, ForeignKey("eval_runs.id", ondelete="CASCADE"), primary_key=True
    )
    case_id = Column(String, primary_key=True)
    query = Column(Text, nullable=False)
    coverage = Column(String, nullable=False)     # full | partial | none
    verdict = Column(String, nullable=False)
    # 1-based rank of the first step from an expected tutorial; None if none in top-k.
    first_hit_rank = Column(Integer, nullable=True)
    expected_video_ids = Column(JSONB, nullable=False)
    retrieved = Column(JSONB, nullable=False)     # [{step_id, video_id, distance, ce_score}]
    error = Column(Text, nullable=True)
    run = relationship("EvalRunDB", back_populates="cases")


# Pydantic models for API / logic layer

class Step(BaseModel):
    id: str
    tutorial_id: str
    library_id: str = DEFAULT_LIBRARY_ID
    step_number: int
    title: str
    description: str
    action_type: Optional[str] = None
    visual_reference: Optional[str] = None
    timestamp_start: Optional[float] = None
    timestamp_end: Optional[float] = None
    transcript_source: Optional[str] = None
    confidence_score: Optional[float] = None


class Tutorial(BaseModel):
    id: str
    library_id: str = DEFAULT_LIBRARY_ID
    source_url: str
    title: Optional[str] = None
    source_type: str = "youtube"
    steps: list[Step] = Field(default_factory=list)
    meta: dict = Field(default_factory=dict)


class Segment(BaseModel):
    """Intermediate object: transcript + frames before LLM structuring."""
    time_start: float
    time_end: float
    transcript: str
    frame_paths: list[str] = Field(default_factory=list)


def get_engine(database_url: str):
    """Engine for the app database. The schema is owned by Alembic
    (``alembic upgrade head``), so nothing is created or altered here.

    The session time zone is pinned to UTC: the models write UTC datetimes into
    ``timestamp without time zone`` columns, and Postgres would otherwise convert
    them using the server's own time zone.
    """
    return create_engine(
        database_url,
        pool_pre_ping=True,
        connect_args={"options": "-c timezone=UTC"},
    )
