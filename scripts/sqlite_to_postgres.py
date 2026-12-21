"""Copy an existing Stepwise SQLite database into Postgres (one-off upgrade).

    alembic upgrade head                                   # target schema first
    python scripts/sqlite_to_postgres.py data/stepwise.db  # then copy

Writes to DATABASE_URL. The target must be freshly migrated: the script refuses
to run if it already holds tutorials. Older SQLite files that predate libraries
(no ``libraries`` table, no ``library_id`` columns) are copied into the default
library, matching what the old startup migration did. Everything is copied in one
transaction, so a failure (e.g. an orphaned row the foreign keys reject) leaves
Postgres untouched.

Chroma vectors are not touched; they stay where they are.
"""

import argparse
import sys
from pathlib import Path

from sqlalchemy import MetaData, create_engine, func, select, text
from sqlalchemy.dialects.postgresql import insert

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from stepwise.config import settings  # noqa: E402
from stepwise.models import DEFAULT_LIBRARY_ID, Base, get_engine  # noqa: E402


def copy(sqlite_path: Path, database_url: str) -> dict[str, int]:
    sqlite = create_engine(f"sqlite:///{sqlite_path}")
    source = MetaData()
    source.reflect(sqlite)
    counts: dict[str, int] = {}

    with sqlite.connect() as src, get_engine(database_url).begin() as dst:
        if dst.scalar(select(func.count()).select_from(Base.metadata.tables["tutorials"])):
            raise SystemExit("Target already has tutorials; refusing to copy over it.")

        # sorted_tables is parent-first, so foreign keys are satisfied as rows land.
        for table in Base.metadata.sorted_tables:
            if table.name not in source.tables:
                counts[table.name] = 0
                continue
            src_table = source.tables[table.name]
            shared = [c.name for c in table.columns if c.name in src_table.columns]
            rows = [dict(r._mapping) for r in src.execute(select(*src_table.c[*shared]))]
            if "library_id" in table.columns:
                for row in rows:
                    row["library_id"] = row.get("library_id") or DEFAULT_LIBRARY_ID
            if rows:
                # The baseline migration already seeded the default library.
                dst.execute(insert(table).on_conflict_do_nothing(), rows)
            counts[table.name] = len(rows)

            # Explicit ids don't advance a serial column's sequence; move it past them.
            pk = list(table.primary_key.columns)
            if rows and len(pk) == 1 and pk[0].autoincrement is True:
                dst.execute(text(
                    f"SELECT setval(pg_get_serial_sequence('{table.name}', '{pk[0].name}'), "
                    f"(SELECT max({pk[0].name}) FROM {table.name}))"
                ))
    return counts


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("sqlite_path", type=Path)
    args = parser.parse_args()
    if not args.sqlite_path.is_file():
        raise SystemExit(f"{args.sqlite_path} not found")

    for name, n in copy(args.sqlite_path, settings.database_url).items():
        print(f"{name:12} {n:6} rows")


if __name__ == "__main__":
    main()
