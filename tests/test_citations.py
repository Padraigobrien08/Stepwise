"""Source numbers: the chat stream asks Claude to cite steps 1..n; query_steps does not.

query_steps feeds the Zendesk app, which would show raw "[1]" markers.
"""

import json
import uuid
from types import SimpleNamespace
from unittest.mock import MagicMock, patch

import numpy as np

from stepwise.indexing.indexer import TEXT_EMB_DIM, _fuse_embeddings, get_db_session
from stepwise.models import LibraryDB, StepDB, TutorialDB
from stepwise.retrieval import retriever

QUESTION = "how do I add a webhook?"


def _library() -> str:
    vec = _fuse_embeddings(np.ones(TEXT_EMB_DIM, dtype=np.float32), None).tolist()
    lib = f"lib-{uuid.uuid4().hex[:8]}"
    with get_db_session() as s:
        s.add(LibraryDB(id=lib, name=lib))
        s.add(TutorialDB(id=f"{lib}-t", library_id=lib, source_url="https://y/v", title="Video"))
        # Tutorial step numbers 7 and 8, so a "Step 7" label can't pass for source number 1.
        # Distinct texts: the retriever drops near-duplicates.
        for n, text in [(7, "Open the webhooks page in settings."),
                        (8, "Paste your endpoint URL and save.")]:
            s.add(StepDB(id=f"{lib}-{n}", library_id=lib, tutorial_id=f"{lib}-t", step_number=n,
                         title=text, description=text, timestamp_start=n * 10.0, embedding=vec))
        s.commit()
    return lib


def _client() -> MagicMock:
    usage = SimpleNamespace(input_tokens=10, output_tokens=5)
    client = MagicMock()
    client.messages.create.return_value = SimpleNamespace(
        content=[SimpleNamespace(text="Save it.")], usage=usage)
    stream = client.messages.stream.return_value.__enter__.return_value
    stream.text_stream = iter(["Open the page [1] ", "and save [2]."])
    stream.get_final_message.return_value = SimpleNamespace(usage=usage)
    return client


def _run(lib: str, stream: bool):
    """Runs a query with the models stubbed and returns (Claude client, result)."""
    text_model = MagicMock()
    text_model.encode.return_value = np.ones(TEXT_EMB_DIM, dtype=np.float32)
    cross_encoder = MagicMock()
    cross_encoder.predict.side_effect = lambda pairs: np.ones(len(pairs))
    client = _client()
    with (
        patch.object(retriever, "_hypothetical_step", return_value=("hypo.", None)),
        patch.object(retriever, "_get_text_model", return_value=text_model),
        patch.object(retriever, "_get_cross_encoder", return_value=cross_encoder),
        patch.object(retriever, "_get_client", return_value=client),
    ):
        if stream:
            events = [json.loads(e.removeprefix("data: "))
                      for e in retriever.query_steps_stream(QUESTION, library_id=lib)]
            return client, events
        return client, retriever.query_steps(QUESTION, library_id=lib)


def test_the_stream_numbers_steps_in_the_order_it_sends_them():
    client, events = _run(_library(), stream=True)

    kwargs = client.messages.stream.call_args.kwargs
    assert kwargs["system"] == retriever.CITED_SYSTEM_PROMPT
    context = kwargs["messages"][-1]["content"]
    # Source number i is the i-th step in the steps event, which is how the page numbers them.
    sent = [s["text"] for s in events[0]["steps"]]
    for i, text in enumerate(sent, 1):
        assert f"[{i}] {text}" in context
    assert "Step 7" not in context and "[3]" not in context


def test_the_answer_reaches_the_page_with_its_markers():
    _, events = _run(_library(), stream=True)
    answer = "".join(e["text"] for e in events if e["type"] == "token")
    assert answer == "Open the page [1] and save [2]."
    assert events[-1] == {"type": "done"}


def test_query_steps_does_not_ask_for_markers():
    client, _ = _run(_library(), stream=False)
    system = client.messages.create.call_args.kwargs["system"]
    assert "square brackets" not in system
