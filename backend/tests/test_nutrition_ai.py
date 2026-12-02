import json

import anthropic
import httpx2
import pytest

from app.services.nutrition import FdcFood, Nutrients
from app.services.nutrition_ai import MAX_TURNS, ClaudeNutritionMatcher

pytestmark = pytest.mark.anyio

STEAK_COOKED = FdcFood(1, "Beef, strip loin, cooked, broiled", Nutrients(290, 30))
STEAK_RAW = FdcFood(2, "Beef, strip loin, raw", Nutrients(180, 22))
ONION = FdcFood(3, "Onions, raw", Nutrients(40, 1.1))


def tool_use(id_: str, name: str, input_: dict) -> dict:
    return {"type": "tool_use", "id": id_, "name": name, "input": input_}


def matcher(turns: list[list[dict]], requests: list) -> ClaudeNutritionMatcher:
    """A matcher whose model answers with each turn's content blocks in order."""

    def handler(request: httpx2.Request) -> httpx2.Response:
        body = json.loads(request.content)
        requests.append(body)
        content = turns[min(len(requests), len(turns)) - 1]
        return httpx2.Response(
            200,
            json={
                "id": f"msg_{len(requests)}",
                "type": "message",
                "role": "assistant",
                "model": body["model"],
                "content": content,
                "stop_reason": "tool_use"
                if any(b["type"] == "tool_use" for b in content)
                else "end_turn",
                "stop_sequence": None,
                "usage": {"input_tokens": 100, "output_tokens": 10},
            },
        )

    client = anthropic.AsyncAnthropic(
        api_key="test", http_client=httpx2.AsyncClient(transport=httpx2.MockTransport(handler))
    )
    return ClaudeNutritionMatcher("test", "claude-haiku-5-5", client=client)


async def search(query: str) -> list[FdcFood] | None:
    if query == "broken":
        return None
    return {
        "ny strip steak": [STEAK_COOKED],
        "beef strip loin raw": [STEAK_COOKED, STEAK_RAW],
        "onions raw": [ONION],
    }.get(query, [])


async def test_searches_again_and_records_the_raw_food():
    requests: list = []
    m = matcher(
        [
            [
                tool_use("a", "usda_search", {"query": "ny strip steak"}),
                tool_use("b", "usda_search", {"query": "onions raw"}),
            ],
            [tool_use("c", "usda_search", {"query": "beef strip loin raw"})],
            [
                tool_use(
                    "d",
                    "record_matches",
                    {
                        "matches": [
                            {"ingredient": "NY strip steak, thin cut", "fdc_id": 2},
                            {"ingredient": "Onions", "fdc_id": 3},
                            {"ingredient": "Saffron", "fdc_id": None},
                        ]
                    },
                )
            ],
        ],
        requests,
    )
    result = await m.match(["ny strip steak, thin cut", "onions", "saffron"], search)
    assert result.foods == {
        "ny strip steak, thin cut": STEAK_RAW,
        "onions": ONION,
        "saffron": None,
    }
    assert result.complete
    assert len(requests) == 3
    assert requests[0]["model"] == "claude-haiku-5-5"
    # Both searches went back in one user message, after the assistant's turn.
    results = requests[1]["messages"][-1]["content"]
    assert [r["tool_use_id"] for r in results] == ["a", "b"]
    assert "Onions, raw" in results[1]["content"]
    assert (result.input_tokens, result.output_tokens) == (300, 30)


async def test_unseen_ids_and_unknown_ingredients_are_dropped():
    m = matcher(
        [
            [
                tool_use(
                    "a",
                    "record_matches",
                    {
                        "matches": [
                            {"ingredient": "onions", "fdc_id": 999},
                            {"ingredient": "not asked", "fdc_id": None},
                        ]
                    },
                )
            ]
        ],
        [],
    )
    result = await m.match(["onions"], search)
    assert result.foods == {"onions": None} and result.complete


async def test_gives_up_after_max_turns():
    requests: list = []
    m = matcher([[tool_use("a", "usda_search", {"query": "onions raw"})]], requests)
    result = await m.match(["onions"], search)
    assert result.foods == {} and not result.complete
    assert result.input_tokens == 100 * MAX_TURNS
    assert len(requests) == MAX_TURNS
    # The last turn is told to record its matches.
    last = requests[-1]["messages"][-1]["content"]
    assert last[-1] == {"type": "text", "text": "Call record_matches now."}


async def test_a_failed_search_makes_the_result_incomplete():
    requests: list = []
    m = matcher(
        [
            [tool_use("a", "usda_search", {"query": "broken"})],
            [
                tool_use(
                    "b", "record_matches", {"matches": [{"ingredient": "garlic", "fdc_id": None}]}
                )
            ],
        ],
        requests,
    )
    result = await m.match(["garlic"], search)
    assert result.foods == {"garlic": None} and not result.complete
    assert "search failed" in requests[1]["messages"][-1]["content"][0]["content"]
