"""The model client (wqops/hub/ai/llm.py), without a network."""

import json

import httpx
import pytest

from wqops.hub.ai import llm as L


def test_a_model_that_cannot_be_made_to_use_a_tool_is_asked_in_words():
    """Some models refuse a forced tool with a 400: the wish goes into the instructions, and is not tried again."""
    seen = []

    def answer(req):
        body = json.loads(req.content)
        seen.append(body)
        if body.get("tool_choice", {}).get("type") == "tool":
            return httpx.Response(400, json={"error": {"message": 'tool_choice: type "tool" is not supported for this '
                                                                  "model."}})
        return httpx.Response(200, json={"content": [{"type": "tool_use", "name": "t", "input": {}}]})

    m = L.Anthropic(key="k", model="m", transport=httpx.MockTransport(answer))
    force = {"type": "tool", "name": "t"}
    for _ in range(2):
        assert m.create("Be brief.", [{"role": "user", "content": "x"}], [{"name": "t"}], tool_choice=force)["content"]
    assert [b["tool_choice"]["type"] for b in seen] == ["tool", "auto", "auto"]
    assert [b["max_tokens"] for b in seen] == [2000, 2000 + L.THINKING, 2000 + L.THINKING]
    assert "calling the tool t" in seen[1]["system"] and "calling the tool" not in seen[0]["system"]
    refuse = httpx.MockTransport(lambda _r: httpx.Response(400, json={"error": {"message": "max_tokens is too high"}}))
    with pytest.raises(L.LlmError, match="max_tokens"):
        L.Anthropic(key="k", model="m", transport=refuse).create("s", [], [], tool_choice=force)
