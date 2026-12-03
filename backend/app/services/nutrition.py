"""Calories and protein per 100 g of an ingredient, from USDA FoodData Central.

Claude also estimates both for every ingredient it writes. Those estimates are used when USDA
has no match, no API key is set, or the match is far from the estimate (see `agrees`).
"""

import asyncio
import logging
import re
from collections.abc import Awaitable, Callable, Sequence
from dataclasses import dataclass, field
from typing import Protocol

import httpx

from app.services.measures import Portion, parse_portions

logger = logging.getLogger(__name__)

FDC_SEARCH_URL = "https://api.nal.usda.gov/fdc/v1/foods/search"
FDC_FOODS_URL = "https://api.nal.usda.gov/fdc/v1/foods"
# Foods per FDC_FOODS_URL request (the API's limit).
FOODS_PER_REQUEST = 20
# Seconds for reading household measures after matching, on top of the match time.
PORTION_SECONDS = 10.0
# FoodData Central nutrient ids. Foundation foods often report energy only as Atwater
# factors (2047, 2048) rather than 1008.
_ENERGY_IDS = (1008, 2048, 2047)
_PROTEIN_ID = 1003
# Results per search, for Claude to choose from.
SEARCH_RESULTS = 5


@dataclass(frozen=True)
class Nutrients:
    kcal_per_100g: float
    protein_g_per_100g: float


@dataclass(frozen=True)
class FdcFood:
    """One FoodData Central search result."""

    fdc_id: int
    description: str
    nutrients: Nutrients


def nutrient_key(name: str) -> str:
    """How ingredient names are compared: lower case, single spaces."""
    return " ".join(name.lower().split())


@dataclass
class NutritionLookup:
    """USDA values by `nutrient_key` (None or missing when unknown), and the Claude tokens the
    lookup used."""

    values: dict[str, Nutrients | None] = field(default_factory=dict)
    # Household measures of each matched food ("1 cup" = 185 g), by `nutrient_key`.
    portions: dict[str, tuple[Portion, ...]] = field(default_factory=dict)
    input_tokens: int = 0
    output_tokens: int = 0


class NutritionSource(Protocol):
    async def lookup_many(self, names: Sequence[str], timeout: float) -> NutritionLookup:
        """Values for each ingredient, spending at most `timeout` seconds on new lookups."""
        ...


class NoNutritionSource:
    """Used when no USDA key is set: every lookup falls back to Claude's estimate."""

    async def lookup_many(self, names: Sequence[str], timeout: float) -> NutritionLookup:
        return NutritionLookup()


# Words that make another entry a different food for measuring: a cup of garlic powder isn't a
# cup of garlic.
_OTHER_FORMS = {
    "imitation",
    "powder",
    "dried",
    "dehydrated",
    "cooked",
    "boiled",
    "baked",
    "roasted",
    "fried",
    "canned",
    "frozen",
    "juice",
    "flour",
    "mashed",
    "drained",
    "condensed",
    "soup",
}


def _description_words(text: str) -> set[str]:
    return set(re.findall(r"[a-z]+", text.lower()))


def parse_fdc_food(food: dict) -> Nutrients | None:
    """Pull kcal and protein per 100 g out of one FoodData Central search result."""
    values = {n.get("nutrientId"): n.get("value") for n in food.get("foodNutrients", [])}
    kcal = next((values[i] for i in _ENERGY_IDS if values.get(i) is not None), None)
    protein = values.get(_PROTEIN_ID)
    if kcal is None or protein is None:
        return None
    return Nutrients(float(kcal), float(protein))


def fdc_food(food: dict) -> FdcFood | None:
    nutrients = parse_fdc_food(food)
    fdc_id = food.get("fdcId")
    if nutrients is None or not isinstance(fdc_id, int):
        return None
    return FdcFood(fdc_id, str(food.get("description", "")), nutrients)


# Claude's estimate and the USDA match disagree when one is more than twice the other and they
# are this far apart per 100 g (so small foods like herbs don't trip it on tiny numbers).
MISMATCH_RATIO = 2.0
MISMATCH_KCAL = 50.0
MISMATCH_PROTEIN_G = 8.0


def _far_apart(a: float, b: float, gap: float) -> bool:
    low, high = sorted((max(0.0, a), max(0.0, b)))
    return high - low > gap and high > MISMATCH_RATIO * low


def agrees(found: Nutrients, estimate: Nutrients) -> bool:
    """False when a USDA match is far from Claude's estimate: likely the wrong food."""
    return not (
        _far_apart(found.kcal_per_100g, estimate.kcal_per_100g, MISMATCH_KCAL)
        or _far_apart(found.protein_g_per_100g, estimate.protein_g_per_100g, MISMATCH_PROTEIN_G)
    )


class UsdaNutrition:
    """FoodData Central search, cached per query for the life of the worker."""

    def __init__(self, api_key: str, client: httpx.AsyncClient | None = None) -> None:
        self._api_key = api_key
        self._client = client or httpx.AsyncClient(timeout=10)
        self._cache: dict[str, list[FdcFood]] = {}
        self._portions: dict[int, tuple[Portion, ...]] = {}

    async def portions(self, fdc_ids: Sequence[int]) -> dict[int, tuple[Portion, ...]]:
        """Household measures of each food, cached by id. Ids USDA couldn't return are left
        out, so a later call tries them again."""
        new = [i for i in dict.fromkeys(fdc_ids) if i not in self._portions]
        for start in range(0, len(new), FOODS_PER_REQUEST):
            batch = new[start : start + FOODS_PER_REQUEST]
            try:
                resp = await self._client.get(
                    FDC_FOODS_URL,
                    params={"fdcIds": ",".join(map(str, batch)), "format": "full"},
                    headers={"X-Api-Key": self._api_key},
                )
                resp.raise_for_status()
                foods = resp.json()
            except (httpx.HTTPError, ValueError) as e:
                logger.warning(
                    "USDA portions failed for %d foods: %s", len(batch), type(e).__name__
                )
                continue
            for food in foods if isinstance(foods, list) else []:
                if isinstance(food, dict) and isinstance(food.get("fdcId"), int):
                    self._portions[food["fdcId"]] = parse_portions(food)
        return {i: self._portions[i] for i in fdc_ids if i in self._portions}

    async def similar_portions(self, food: FdcFood) -> tuple[Portion, ...]:
        """Measures from another entry for the same food, or () when none has any.

        The other entry's description has every word of this one's and at most two more, none
        of them a different form of the food: "Garlic, raw" in Foundation and in SR Legacy;
        "Rice, white, long grain, unenriched, raw" and "Rice, white, long-grain, regular, raw,
        unenriched". Not "Cheese, cheddar" and "Cheese, american cheddar, imitation".
        """
        want = _description_words(food.description)
        extra = {
            f.fdc_id: _description_words(f.description) - want
            for f in await self.search(food.description) or []
            if f.fdc_id != food.fdc_id and want <= _description_words(f.description)
        }
        others = sorted(
            (i for i, words in extra.items() if len(words) <= 2 and not words & _OTHER_FORMS),
            key=lambda i: len(extra[i]),
        )
        found = await self.portions(others)
        return next((found[i] for i in others if found.get(i)), ())

    async def search(self, query: str) -> list[FdcFood] | None:
        """The top results with calories and protein, [] when none match, None if USDA fails."""
        key = nutrient_key(query)
        if key not in self._cache:
            found = await self._search(key)
            if found is None:
                return None
            self._cache[key] = found
        return self._cache[key]

    async def _search(self, query: str) -> list[FdcFood] | None:
        try:
            resp = await self._client.get(
                FDC_SEARCH_URL,
                params={
                    "query": query,
                    # Generic foods, not branded products.
                    "dataType": "Foundation,SR Legacy",
                    "pageSize": SEARCH_RESULTS,
                },
                # The key goes in a header, so it never shows up in a logged URL.
                headers={"X-Api-Key": self._api_key},
            )
            resp.raise_for_status()
        except httpx.HTTPError as e:
            # Not cached, so a later search can try again. The error's text has the URL.
            why = (
                f"HTTP {e.response.status_code}"
                if isinstance(e, httpx.HTTPStatusError)
                else type(e).__name__
            )
            logger.warning("USDA search failed for %r: %s", query, why)
            return None
        foods = (fdc_food(f) for f in resp.json().get("foods", []))
        return [f for f in foods if f is not None]


@dataclass
class MatchResult:
    # The entry picked for each ingredient Claude recorded (None: no result is that food).
    foods: dict[str, FdcFood | None]
    # False when Claude never recorded its matches or a search failed, so a missing or None
    # match may just mean it couldn't look.
    complete: bool
    input_tokens: int = 0
    output_tokens: int = 0


class NutritionMatcher(Protocol):
    async def match(
        self, names: list[str], search: Callable[[str], Awaitable[list[FdcFood] | None]]
    ) -> MatchResult: ...


class MatchedNutrition:
    """USDA values for ingredients, with Claude picking each one's USDA entry.

    The first search hit is often the wrong food ("garlic" can come back as garlic powder), so
    a fast model searches, reads the results and searches again until it finds the raw food.
    Matches are cached by name for the life of the worker, across plans.
    """

    def __init__(self, usda: UsdaNutrition, matcher: NutritionMatcher) -> None:
        self._usda = usda
        self._matcher = matcher
        self._cache: dict[str, Nutrients | None] = {}
        # The matched USDA entry of each ingredient, for its household measures.
        self._foods: dict[str, FdcFood] = {}

    async def lookup_many(self, names: Sequence[str], timeout: float) -> NutritionLookup:
        keys = list(dict.fromkeys(nutrient_key(n) for n in names if n.strip()))
        new = [k for k in keys if k not in self._cache]
        lookup = NutritionLookup()
        if new and timeout > 0:
            try:
                async with asyncio.timeout(timeout):
                    result = await self._matcher.match(new, self._usda.search)
            except Exception:
                # Claude's estimates cover the plan; nothing is cached, so the next plan retries.
                logger.exception("USDA matching failed for %d ingredients", len(new))
            else:
                lookup.input_tokens = result.input_tokens
                lookup.output_tokens = result.output_tokens
                for key in new:
                    food = result.foods.get(key)
                    # A match is kept for good. "No match" is kept only when Claude recorded it
                    # after every search worked, so an outage doesn't stick for the worker's life.
                    if food is not None or (result.complete and key in result.foods):
                        self._cache[key] = food.nutrients if food else None
                    if food is not None:
                        self._foods[key] = food
                    logger.info(
                        "USDA match %r -> %s",
                        key,
                        f"{food.fdc_id} {food.description}" if food else None,
                    )
        lookup.values = {k: self._cache.get(k) for k in keys}
        lookup.portions = await self._measures(keys)
        return lookup

    async def _measures(self, keys: list[str]) -> dict[str, tuple[Portion, ...]]:
        foods = {k: self._foods[k] for k in keys if k in self._foods}
        measures: dict[str, tuple[Portion, ...]] = {}
        if not foods:
            return measures
        try:
            async with asyncio.timeout(PORTION_SECONDS):
                found = await self._usda.portions([f.fdc_id for f in foods.values()])
                measures |= {k: found[f.fdc_id] for k, f in foods.items() if found.get(f.fdc_id)}
                # Foundation entries often list only a serving size. The SR Legacy entry for
                # the same food usually has its cups and spoons.
                for key, food in foods.items():
                    if (
                        key not in measures
                        and food.fdc_id in found
                        and (portions := await self._usda.similar_portions(food))
                    ):
                        measures[key] = portions
        except TimeoutError:
            # Claude's estimates of the rest cover the plan.
            logger.warning("USDA portions timed out for %d foods", len(foods))
        return measures
