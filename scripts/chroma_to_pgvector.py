"""Copy existing Chroma vectors into the Postgres vector columns (one-off upgrade).

    alembic upgrade head                                    # vector columns first
    python scripts/sqlite_to_postgres.py data/stepwise.db   # rows, if coming from SQLite
    python scripts/chroma_to_pgvector.py data/chroma        # then the vectors

Writes to DATABASE_URL. The vectors are copied as stored, not recomputed:
/admin/reindex re-embeds from frame files, and a frame path that doesn't resolve
where it runs (e.g. a Docker-written /app/... path on the host) silently loses
the step's image half. Only empty columns are filled, so the script is safe to
re-run and never overwrites a vector that indexing has written since. Everything
is written in one transaction. Chroma itself is only read.
"""
import argparse
import sys
from pathlib import Path

from sqlalchemy import bindparam, func, select, update

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
from stepwise.config import settings  # noqa: E402
from stepwise.models import Base, get_engine  # noqa: E402

# Chroma collection -> (table, vector column)
_TARGETS = {"steps": ("steps", "embedding"), "tutorial_centroids": ("tutorials", "centroid")}


def copy(chroma_client, database_url: str) -> dict[str, dict[str, int]]:
    report: dict[str, dict[str, int]] = {}
    with get_engine(database_url).begin() as dst:
        for collection, (table_name, column) in _TARGETS.items():
            table = Base.metadata.tables[table_name]
            vec = table.c[column]
            stored = chroma_client.get_or_create_collection(collection).get(
                include=["embeddings"]
            )
            ids = stored["ids"]
            existing = set(dst.scalars(select(table.c.id).where(table.c.id.in_(ids))))
            empty_before = dst.scalar(select(func.count()).where(vec.is_(None)))

            rows = [
                {"_id": i, "_vec": list(e)}
                for i, e in zip(ids, stored["embeddings"], strict=True)
                if i in existing
            ]
            if rows:
                dst.execute(
                    update(table)
                    .where(table.c.id == bindparam("_id"), vec.is_(None))
                    .values({column: bindparam("_vec")}),
                    rows,
                )

            empty_after = dst.scalar(select(func.count()).where(vec.is_(None)))
            report[table_name] = {
                "in_chroma": len(ids),
                "copied": empty_before - empty_after,
                "no_matching_row": len(ids) - len(existing),
                "still_empty": empty_after,
            }
    return report


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("chroma_path", type=Path, nargs="?", default=settings.chroma_path)
    args = parser.parse_args()
    if not args.chroma_path.is_dir():
        raise SystemExit(f"{args.chroma_path} not found")

    try:
        import chromadb
    except ImportError:
        raise SystemExit(
            "chromadb is no longer a Stepwise dependency; for this one-off copy run:\n"
            "  pip install chromadb"
        ) from None

    client = chromadb.PersistentClient(path=str(args.chroma_path))
    for table, counts in copy(client, settings.database_url).items():
        print(f"{table:10} " + "  ".join(f"{k} {v}" for k, v in counts.items()))


if __name__ == "__main__":
    main()
