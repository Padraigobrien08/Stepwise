"""structure_segment against the real SDK method signature.

A plain MagicMock client accepts any keyword, which is how an invalid
`betas=` argument shipped: every real call raised TypeError before reaching
the API. autospec makes the mock reject arguments the installed SDK rejects.
"""

from types import SimpleNamespace
from unittest.mock import patch

import anthropic

from stepwise.models import Segment
from stepwise.structuring import structurer


def test_structure_segment_calls_sdk_with_valid_arguments():
    client = anthropic.Anthropic(api_key="test-key")
    tool_use = SimpleNamespace(type="tool_use", input={"steps": [{
        "title": "Open settings",
        "description": "Click the gear icon.",
        "action_type": "click",
        "confidence": 0.9,
    }]})

    with (
        patch.object(structurer, "_get_client", return_value=client),
        patch.object(client.messages, "create", autospec=True,
                     return_value=SimpleNamespace(content=[tool_use])) as create,
    ):
        steps = structurer.structure_segment(
            "tut-1", Segment(time_start=0, time_end=5, transcript="click the gear"), 1
        )

    create.assert_called_once()
    assert [(s.step_number, s.title) for s in steps] == [(1, "Open settings")]
