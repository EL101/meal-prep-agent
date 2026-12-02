"""Claude picks each ingredient's USDA FoodData Central entry, searching until it finds it.

This runs on the fast model: it's lookup work, and the recipes are already written. Code still
checks each match against the recipe writer's own estimate before using it (`agrees`).
"""

import asyncio
import logging
from collections.abc import Awaitable, Callable

import anthropic

from app.services.nutrition import FdcFood, MatchResult, nutrient_key

logger = logging.getLogger(__name__)

# Model turns before giving up on matches that weren't recorded.
MAX_TURNS = 6

_SYSTEM = """You match recipe ingredients to USDA FoodData Central entries, so a meal planner \
gets accurate calories and protein.

- Recipe amounts are raw weights, as bought. Pick the raw, unprepared form of a fresh food \
(meat, fish, eggs, vegetables, fruit, grains, dried beans). Never pick a cooked, fried, \
dried, powdered or dehydrated entry for a fresh ingredient.
- For a product that is bought prepared (bread, cheese, canned beans, broth, sauces, tortillas), \
pick that product.
- Search with plain food words, like "beef strip loin raw" or "onions raw". Leave out brands, \
cut sizes and prep words such as "thin cut", "diced" or "boneless" when they don't change the \
food.
- Search for several ingredients at once with parallel usda_search calls. When no result is \
the same food, search again with other words.
- When you are done, call record_matches once with every ingredient. Use null when no result \
you saw is the same food. Only use fdc_ids from search results."""

_SEARCH_TOOL = {
    "name": "usda_search",
    "description": (
        "Search USDA FoodData Central (Foundation and SR Legacy foods). Returns up to 5 "
        "entries with their fdc_id, description, and kcal and protein per 100 g."
    ),
    "input_schema": {
        "type": "object",
        "properties": {"query": {"type": "string", "description": "Plain food words"}},
        "required": ["query"],
        "additionalProperties": False,
    },
    "strict": True,
}

_RECORD_TOOL = {
    "name": "record_matches",
    "description": "Record the USDA entry for every ingredient. Call once, at the end.",
    "input_schema": {
        "type": "object",
        "properties": {
            "matches": {
                "type": "array",
                "items": {
                    "type": "object",
                    "properties": {
                        "ingredient": {"type": "string"},
                        "fdc_id": {"type": ["integer", "null"]},
                    },
                    "required": ["ingredient", "fdc_id"],
                    "additionalProperties": False,
                },
            }
        },
        "required": ["matches"],
        "additionalProperties": False,
    },
    "strict": True,
}


def _results_text(foods: list[FdcFood] | None) -> str:
    if foods is None:
        return "The search failed. Try again, or record null for this ingredient."
    if not foods:
        return "No results."
    return "\n".join(
        f"fdc_id {f.fdc_id}: {f.description} ({f.nutrients.kcal_per_100g:g} kcal, "
        f"{f.nutrients.protein_g_per_100g:g} g protein per 100 g)"
        for f in foods
    )


class ClaudeNutritionMatcher:
    def __init__(self, api_key: str, model: str, client: anthropic.AsyncAnthropic | None = None):
        self._client = client or anthropic.AsyncAnthropic(api_key=api_key)
        self._model = model

    async def match(
        self, names: list[str], search: Callable[[str], Awaitable[list[FdcFood] | None]]
    ) -> MatchResult:
        """The USDA entry Claude picked for each name (by `nutrient_key`), or None.

        One matcher serves every plan in a worker, so all state is local to the call.
        """
        seen: dict[int, FdcFood] = {}
        searches_failed = False
        input_tokens = output_tokens = 0
        messages: list[dict] = [
            {"role": "user", "content": "Ingredients:\n" + "\n".join(f"- {n}" for n in names)}
        ]
        for turn in range(MAX_TURNS):
            response = await self._client.messages.create(
                model=self._model,
                max_tokens=16000,
                system=_SYSTEM,
                tools=[_SEARCH_TOOL, _RECORD_TOOL],
                messages=messages,
                output_config={"effort": "medium"},
            )
            input_tokens += response.usage.input_tokens
            output_tokens += response.usage.output_tokens
            uses = [b for b in response.content if b.type == "tool_use"]
            for use in uses:
                if use.name == "record_matches":
                    logger.info(
                        "USDA matching: %d turns, %d in / %d out tokens",
                        turn + 1,
                        input_tokens,
                        output_tokens,
                    )
                    return MatchResult(
                        self._recorded(use.input, names, seen),
                        complete=not searches_failed,
                        input_tokens=input_tokens,
                        output_tokens=output_tokens,
                    )
            if response.stop_reason != "tool_use" or not uses:
                break
            searches = [u for u in uses if u.name == "usda_search"]
            found = await asyncio.gather(*(search(str(u.input.get("query", ""))) for u in searches))
            results: list[dict] = []
            for use, foods in zip(searches, found, strict=True):
                if foods is None:
                    searches_failed = True
                else:
                    seen.update((f.fdc_id, f) for f in foods)
                results.append(
                    {"type": "tool_result", "tool_use_id": use.id, "content": _results_text(foods)}
                )
            if turn == MAX_TURNS - 2:
                results.append({"type": "text", "text": "Call record_matches now."})
            messages += [
                {"role": "assistant", "content": response.content},
                {"role": "user", "content": results},
            ]
        logger.warning("USDA matching ended without recording matches (%s)", response.stop_reason)
        return MatchResult(
            {}, complete=False, input_tokens=input_tokens, output_tokens=output_tokens
        )

    @staticmethod
    def _recorded(
        data: dict, names: list[str], seen: dict[int, FdcFood]
    ) -> dict[str, FdcFood | None]:
        wanted = {nutrient_key(n) for n in names}
        matches: dict[str, FdcFood | None] = {}
        for entry in data.get("matches", []):
            key = nutrient_key(str(entry.get("ingredient", "")))
            fdc_id = entry.get("fdc_id")
            if key not in wanted:
                continue
            # An id Claude never saw in a result could be any food.
            matches[key] = seen.get(fdc_id) if isinstance(fdc_id, int) else None
            if isinstance(fdc_id, int) and fdc_id not in seen:
                logger.warning("USDA match for %r named unseen fdc_id %s", key, fdc_id)
        return matches
