"""The step fields query_steps returns, for the chat page's per-tutorial video strips.

Fields are only ever added here: the Zendesk app and the evals read this output.
"""

import uuid
from types import SimpleNamespace
from unittest.mock import MagicMock, patch

import numpy as np

from stepwise.indexing.indexer import TEXT_EMB_DIM, _fuse_embeddings, get_db_session
from stepwise.models import LibraryDB, StepDB, TutorialDB

OLD_FIELDS = {
    "step_number", "step_id", "tutorial_id", "timestamp_start", "visual_reference",
    "text", "distance", "ce_score", "tutorial_title", "source_url", "source_type",
    "video_id",
}


def _library() -> tuple[str, str, str]:
    """A video tutorial (two searchable steps and one without a vector) and a
    screenshot tutorial with no times."""
    vec = _fuse_embeddings(np.ones(TEXT_EMB_DIM, dtype=np.float32), None).tolist()
    lib = f"lib-{uuid.uuid4().hex[:8]}"
    video, shots = f"{lib}-video", f"{lib}-shots"
    with get_db_session() as s:
        s.add(LibraryDB(id=lib, name=lib))
        s.add(TutorialDB(id=video, library_id=lib, source_url="https://y/v", title="Video"))
        s.add(TutorialDB(id=shots, library_id=lib, source_url="https://y/s", title="Shots",
                         source_type="screenshot"))
        # Distinct texts: the retriever drops near-duplicates.
        for n, (title, desc, start, end, emb) in enumerate([
            ("Open settings", "Find the cog in the top bar.", 5.0, 20.0, vec),
            ("Create a webhook", "Paste your endpoint URL and pick events.", 20.0, 41.5, vec),
            ("Send a test event", "Use the CLI to trigger one.", 41.5, 90.0, None),
        ], 1):
            s.add(StepDB(id=f"{video}-{n}", library_id=lib, tutorial_id=video, step_number=n,
                         title=title, description=desc,
                         timestamp_start=start, timestamp_end=end, embedding=emb))
        s.add(StepDB(id=f"{shots}-1", library_id=lib, tutorial_id=shots, step_number=1,
                     title="Save the form", description="Press Save.", embedding=vec))
        s.commit()
    return lib, video, shots


def _query(lib: str, stream: bool = False) -> dict:
    """query_steps' result, or with stream=True the first event the chat page reads."""
    import json

    from stepwise.retrieval import retriever

    text_model = MagicMock()
    text_model.encode.return_value = np.ones(TEXT_EMB_DIM, dtype=np.float32)
    cross_encoder = MagicMock()
    cross_encoder.predict.side_effect = lambda pairs: np.ones(len(pairs))
    client = MagicMock()
    client.messages.create.return_value = SimpleNamespace(
        content=[SimpleNamespace(text="Click the button.")],
        usage=SimpleNamespace(input_tokens=10, output_tokens=5),
    )
    with (
        patch.object(retriever, "_hypothetical_step", return_value=("hypo.", None)),
        patch.object(retriever, "_get_text_model", return_value=text_model),
        patch.object(retriever, "_get_cross_encoder", return_value=cross_encoder),
        patch.object(retriever, "_get_client", return_value=client),
    ):
        if stream:
            first = next(retriever.query_steps_stream("how do I click the button?", library_id=lib))
            return json.loads(first.removeprefix("data: "))
        return retriever.query_steps("how do I click the button?", library_id=lib)


def test_steps_carry_title_description_and_end_time():
    lib, video, _ = _library()
    steps = {s["step_id"]: s for s in _query(lib)["steps"]}

    second = steps[f"{video}-2"]
    assert second["title"] == "Create a webhook"
    assert second["description"] == "Paste your endpoint URL and pick events."
    assert second["timestamp_end"] == 41.5


def test_tutorial_step_count_and_length_cover_every_step():
    # Step 3 has no vector, so it is never retrieved, but it still counts.
    lib, video, shots = _library()
    steps = _query(lib)["steps"]

    video_step = next(s for s in steps if s["tutorial_id"] == video)
    assert video_step["tutorial_step_count"] == 3
    assert video_step["tutorial_length_s"] == 90.0

    shot_step = next(s for s in steps if s["tutorial_id"] == shots)
    assert shot_step["tutorial_step_count"] == 1
    assert shot_step["tutorial_length_s"] is None
    assert shot_step["timestamp_end"] is None


def test_existing_fields_are_unchanged():
    lib, video, shots = _library()
    steps = {s["step_id"]: s for s in _query(lib)["steps"]}

    assert all(OLD_FIELDS <= s.keys() for s in steps.values())
    assert steps[f"{video}-1"]["text"] == "Open settings. Find the cog in the top bar."
    assert steps[f"{video}-1"]["timestamp_start"] == 5.0
    # A step with no time still reads 0 here: clients use source_type, not this.
    assert steps[f"{shots}-1"]["timestamp_start"] == 0


def test_the_streamed_steps_event_carries_the_same_fields():
    # The chat page reads query_steps_stream, which sends steps before calling Claude.
    lib, video, _ = _library()
    event = _query(lib, stream=True)

    assert event["type"] == "steps"
    second = next(s for s in event["steps"] if s["step_id"] == f"{video}-2")
    assert (second["title"], second["timestamp_end"]) == ("Create a webhook", 41.5)
    assert (second["tutorial_step_count"], second["tutorial_length_s"]) == (3, 90.0)
