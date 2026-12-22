"""Queries are embedded as text only."""

import uuid
from unittest.mock import MagicMock, patch

import numpy as np

from stepwise.indexing.indexer import TEXT_EMB_DIM
from stepwise.retrieval.retriever import _lookup

R = "stepwise.retrieval.retriever"


class TestLookupNoClip:
    def test_lookup_does_not_load_clip_model(self):
        mock_text_model = MagicMock()
        mock_text_model.encode.return_value = np.ones(TEXT_EMB_DIM, dtype=np.float32)

        with (
            patch(f"{R}._hypothetical_step", return_value=("hypo step.", None)),
            patch("stepwise.retrieval.retriever._get_text_model", return_value=mock_text_model),
            patch("stepwise.indexing.indexer._get_clip_model") as mock_clip,
        ):
            # A library with no steps: the lookup runs end to end and returns nothing.
            _lookup("how do I refund?", f"empty-{uuid.uuid4().hex[:8]}", None, 5, [])

        mock_clip.assert_not_called()
