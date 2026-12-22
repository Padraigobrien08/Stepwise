"""Library/workspace scoping: proves queries never cross the library boundary."""

import uuid
from unittest.mock import MagicMock, patch

import numpy as np
import pytest

from stepwise.indexing.indexer import TEXT_EMB_DIM


def _two_libraries() -> tuple[str, str]:
    """Two libraries, one tutorial each, two steps per tutorial, all with vectors."""
    from stepwise.indexing.indexer import _fuse_embeddings, get_db_session
    from stepwise.models import LibraryDB, StepDB, TutorialDB

    vec = _fuse_embeddings(np.ones(TEXT_EMB_DIM, dtype=np.float32), None).tolist()
    libs = (f"libA-{uuid.uuid4().hex[:8]}", f"libB-{uuid.uuid4().hex[:8]}")
    with get_db_session() as session:
        for lib in libs:
            session.add(LibraryDB(id=lib, name=lib))
            session.add(TutorialDB(id=f"{lib}-t", library_id=lib, source_url=f"https://y/{lib}"))
            for n in (1, 2):
                session.add(StepDB(id=f"{lib}-s{n}", library_id=lib, tutorial_id=f"{lib}-t",
                                   step_number=n, title=f"Step {n}", description="Do it.",
                                   embedding=vec))
        session.commit()
    return libs


class TestCrossLibraryIsolation:
    def _lookup(self, library_id):
        from stepwise.retrieval import retriever

        text_model = MagicMock()
        text_model.encode.return_value = np.ones(TEXT_EMB_DIM, dtype=np.float32)
        cross_encoder = MagicMock()
        cross_encoder.predict.side_effect = lambda pairs: np.ones(len(pairs))

        with (
            patch.object(retriever, "_hypothetical_step", return_value=("hypo.", None)),
            patch.object(retriever, "_get_text_model", return_value=text_model),
            patch.object(retriever, "_get_cross_encoder", return_value=cross_encoder),
        ):
            return retriever._lookup("how?", library_id, None, 5, [])

    def test_query_returns_only_its_library(self):
        lib_a, lib_b = _two_libraries()
        _docs, metas_a, _dists, _timing = self._lookup(lib_a)
        assert metas_a, "expected results in libA"
        assert {m["library_id"] for m in metas_a} == {lib_a}
        assert {m["step_id"] for m in metas_a} <= {f"{lib_a}-s1", f"{lib_a}-s2"}

        _docs, metas_b, _dists, _timing = self._lookup(lib_b)
        assert {m["library_id"] for m in metas_b} == {lib_b}
        assert {m["step_id"] for m in metas_b} <= {f"{lib_b}-s1", f"{lib_b}-s2"}


class TestIndexWritesLibrary:
    def test_indexed_step_rows_carry_library_id(self):
        from stepwise.indexing import indexer
        from stepwise.models import LibraryDB, Step, StepDB, Tutorial

        lib, tid = f"lib-{uuid.uuid4().hex[:8]}", f"tut-{uuid.uuid4().hex[:8]}"
        with indexer.get_db_session() as session:
            session.add(LibraryDB(id=lib, name=lib))
            session.commit()
        tutorial = Tutorial(
            id=tid,
            library_id=lib,
            source_url=f"https://example.com/{tid}",
            title="A",
            steps=[
                Step(id=f"{tid}-1", tutorial_id=tid, library_id=lib,
                     step_number=1, title="One", description="Do one."),
                Step(id=f"{tid}-2", tutorial_id=tid, library_id=lib,
                     step_number=2, title="Two", description="Do two."),
            ],
        )
        text_model = MagicMock()
        text_model.encode.return_value = np.ones((2, TEXT_EMB_DIM), dtype=np.float32)

        with (
            patch.object(indexer, "_get_text_model", return_value=text_model),
            patch.object(indexer, "_get_clip_model", return_value=MagicMock()),
        ):
            indexer.index_tutorial(tutorial)

        with indexer.get_db_session() as session:
            rows = session.query(StepDB).filter_by(tutorial_id=tid).all()
            assert len(rows) == 2 and {r.library_id for r in rows} == {lib}


class TestQueryLogScoped:
    def test_query_log_written_with_library_id(self):
        from stepwise.indexing.indexer import get_db_session
        from stepwise.models import LibraryDB, QueryLogDB
        from stepwise.retrieval import retriever

        lib = f"lib-{uuid.uuid4().hex[:8]}"
        with get_db_session() as session:
            session.add(LibraryDB(id=lib, name="Scoped"))
            session.commit()
        # Empty library → early return after writing the log (no LLM call needed).
        text_model = MagicMock()
        text_model.encode.return_value = np.ones(TEXT_EMB_DIM, dtype=np.float32)

        with (
            patch.object(retriever, "_hypothetical_step", return_value=("hypo.", None)),
            patch.object(retriever, "_get_text_model", return_value=text_model),
        ):
            result = retriever.query_steps("anything", library_id=lib)

        assert result["steps"] == []
        with get_db_session() as session:
            row = session.query(QueryLogDB).filter_by(library_id=lib).first()
        assert row is not None
        assert row.library_id == lib


class TestLibraryApi:
    def test_create_and_list_libraries(self, app_client):
        resp = app_client.post("/libraries", json={"name": "Stripe"})
        assert resp.status_code == 201
        created = resp.json()
        assert created["name"] == "Stripe"

        listed = app_client.get("/libraries").json()
        ids = {lib["id"] for lib in listed}
        assert "local" in ids            # default library always present
        assert created["id"] in ids

    def test_tutorials_filtered_by_library(self, app_client):
        from stepwise.indexing.indexer import get_db_session
        from stepwise.models import LibraryDB, TutorialDB

        lib_a, lib_b = f"a-{uuid.uuid4().hex[:6]}", f"b-{uuid.uuid4().hex[:6]}"
        with get_db_session() as session:
            session.add_all([LibraryDB(id=lib_a, name="A"), LibraryDB(id=lib_b, name="B")])
            session.add(TutorialDB(id=f"t-{lib_a}", library_id=lib_a,
                                   source_url=f"u://{lib_a}", title="A"))
            session.add(TutorialDB(id=f"t-{lib_b}", library_id=lib_b,
                                   source_url=f"u://{lib_b}", title="B"))
            session.commit()

        got = app_client.get(f"/tutorials?library_id={lib_a}").json()
        ids = {t["id"] for t in got}
        assert f"t-{lib_a}" in ids
        assert f"t-{lib_b}" not in ids

    @pytest.mark.parametrize("path, kwargs", [
        ("/ingest", {"json": {"url": "https://youtu.be/dQw4w9WgXcQ"}}),
        ("/ingest/images", {"data": {"title": "t"}, "files": {"files": ("a.png", b"x")}}),
        ("/ingest/notion", {"json": {"page_id": "p", "notion_token": "t"}}),
        ("/ingest/drive", {"json": {"source_url": "d://x", "title": "t", "video_id": "v",
                                    "transcript": [], "frames": []}}),
        ("/watchers", {"json": {"source_type": "youtube_channel", "source_id": "c"}}),
        ("/query", {"json": {"query": "q"}}),
        ("/query/sync", {"json": {"query": "q"}}),
        ("/feedback", {"json": {"query": "q", "step_id": "s", "helpful": True}}),
    ])
    def test_unknown_library_is_404(self, app_client, path, kwargs):
        # Postgres would reject the write with a foreign-key error (a 500), or the
        # retriever would drop the query log; reject the request up front instead.
        if "json" in kwargs:
            kwargs["json"]["library_id"] = "no-such-library"
        else:
            kwargs["data"]["library_id"] = "no-such-library"
        resp = app_client.post(path, **kwargs)
        assert resp.status_code == 404
        assert resp.json()["detail"] == "Library not found"
