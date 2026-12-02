import json

import anthropic
import httpx2
import pytest

from app.services.recipe_ai import ClaudeRecipeDrafter, PlanGenerationError

pytestmark = pytest.mark.anyio

ANALYSIS = {
    "restricted_terms": ["peanuts", "peanut butter"],
    "dish_count": 3,
    "staples_on_hand": True,
    "taste_notes": "easy",
    "inventory": [{"name": "Eggs", "grams": 300}],
}


def drafter(stop_reason: str = "end_turn", requests: list | None = None) -> ClaudeRecipeDrafter:
    def handler(request: httpx2.Request) -> httpx2.Response:
        body = json.loads(request.content)
        if requests is not None:
            requests.append(body)
        return httpx2.Response(
            200,
            json={
                "id": "msg_1",
                "type": "message",
                "role": "assistant",
                "model": body["model"],
                "content": [{"type": "text", "text": json.dumps(ANALYSIS)}],
                "stop_reason": stop_reason,
                "stop_sequence": None,
                "usage": {"input_tokens": 10, "output_tokens": 20},
            },
        )

    client = anthropic.AsyncAnthropic(
        api_key="test", http_client=httpx2.AsyncClient(transport=httpx2.MockTransport(handler))
    )
    return ClaudeRecipeDrafter(
        "test", "claude-opus-5-5", client=client, fast_model="claude-haiku-5-5"
    )


async def test_structured_output_and_token_counts():
    requests: list = []
    d = drafter(requests=requests)
    analysis = await d.analyze(["peanuts"], "only 3 dishes", [{"name": "Eggs", "quantity": 6}])
    assert analysis.dish_count == 3 and analysis.inventory[0].grams == 300
    assert (d.input_tokens, d.output_tokens) == (10, 20)
    (body,) = requests
    assert body["output_config"]["format"]["type"] == "json_schema"
    assert body["thinking"] == {"type": "adaptive"}
    # Reading the request is lookup work, on the fast model (which has no fallback).
    assert body["model"] == "claude-haiku-5-5"
    assert "fallbacks" not in body


async def test_refusal_fails_the_plan():
    with pytest.raises(PlanGenerationError):
        await drafter(stop_reason="refusal").analyze([], "", [])


def test_no_key_fails_early():
    with pytest.raises(PlanGenerationError, match="no Anthropic key"):
        ClaudeRecipeDrafter("", "claude-opus-5-5")
