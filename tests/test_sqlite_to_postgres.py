"""The one-off SQLite → Postgres copy script, against a freshly migrated database."""

import importlib.util
import sqlite3
import uuid
from pathlib import Path

import pytest
from alembic import command
from alembic.config import Config
from sqlalchemy import create_engine, text

import stepwise.config

REPO = Path(__file__).parent.parent
_spec = importlib.util.spec_from_file_location(
    "sqlite_to_postgres", REPO / "scripts" / "sqlite_to_postgres.py"
)
sqlite_to_postgres = importlib.util.module_from_spec(_spec)
_spec.loader.exec_module(sqlite_to_postgres)


@pytest.fixture
def target_url(monkeypatch):
    """A new, migrated database; the session's shared one already holds rows."""
    # Looked up now, not at import: test_config reloads stepwise.config.
    settings = stepwise.config.settings
    server = create_engine(settings.database_url, isolation_level="AUTOCOMMIT")
    name = f"stepwise_copy_{uuid.uuid4().hex[:8]}"
    with server.connect() as conn:
        conn.execute(text(f'CREATE DATABASE "{name}"'))
    url = server.url.set(database=name).render_as_string(hide_password=False)
    monkeypatch.setattr(settings, "database_url", url)  # migrations/env.py reads it
    command.upgrade(Config(str(REPO / "alembic.ini")), "head")
    yield url
    with server.connect() as conn:
        conn.execute(text(f'DROP DATABASE "{name}" WITH (FORCE)'))
    server.dispose()


def _legacy_sqlite(path: Path) -> Path:
    """Pre-libraries schema (no library_id), plus job_events rows with explicit ids."""
    db = sqlite3.connect(path)
    db.executescript("""
        CREATE TABLE tutorials (id VARCHAR PRIMARY KEY, source_url VARCHAR NOT NULL,
            title VARCHAR, source_type VARCHAR, meta JSON);
        CREATE TABLE jobs (id VARCHAR PRIMARY KEY, status VARCHAR, created_at DATETIME);
        CREATE TABLE job_events (id INTEGER PRIMARY KEY, job_id VARCHAR NOT NULL,
            stage VARCHAR, level VARCHAR NOT NULL, message TEXT NOT NULL, created_at DATETIME);
        INSERT INTO tutorials VALUES ('t1', 'https://y/1', 'One', 'youtube', '{"video_id": "v1"}');
        INSERT INTO jobs VALUES ('j1', 'done', '2026-07-01 10:00:00.000000');
        INSERT INTO job_events VALUES (1, 'j1', NULL, 'info', 'a', '2026-07-01 10:00:00.000000');
        INSERT INTO job_events VALUES (7, 'j1', NULL, 'info', 'b', '2026-07-01 10:00:01.000000');
    """)
    db.commit()
    db.close()
    return path


def test_copies_legacy_rows_into_default_library(tmp_path, target_url):
    counts = sqlite_to_postgres.copy(_legacy_sqlite(tmp_path / "old.db"), target_url)

    assert counts["tutorials"] == 1 and counts["job_events"] == 2
    with create_engine(target_url).connect() as conn:
        lib, meta = conn.execute(text("SELECT library_id, meta FROM tutorials")).one()
        assert lib == "local"
        assert meta == {"video_id": "v1"}
        # A new event must not collide with the copied explicit ids (1 and 7).
        new_id = conn.execute(text(
            "INSERT INTO job_events (job_id, level, message) "
            "VALUES ('j1', 'info', 'c') RETURNING id"
        )).scalar()
        assert new_id == 8


def test_refuses_a_target_that_already_has_tutorials(tmp_path, target_url):
    sqlite_to_postgres.copy(_legacy_sqlite(tmp_path / "old.db"), target_url)

    with pytest.raises(SystemExit, match="refusing"):
        sqlite_to_postgres.copy(_legacy_sqlite(tmp_path / "again.db"), target_url)
