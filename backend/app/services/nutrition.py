"""Calories and protein per 100 g of an ingredient, from USDA FoodData Central.

Claude also estimates both for every ingredient it writes. Those estimates are used when USDA
has no match, no API key is set, or the match is far from the estimate (see `agrees`).
"""

import asyncio
import logging
from collections.abc import Awaitable, Callable, Sequence
from dataclasses import dataclass
from typing import Protocol

import httpx

logger = logging.getLogger(__name__)

FDC_SEARCH_URL = "https://api.nal.usda.gov/fdc/v1/foods/search"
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


class NutritionSource(Protocol):
    async def lookup_many(self, names: Sequence[str]) -> dict[str, Nutrients | None]:
        """USDA values for each ingredient, by `nutrient_key`; None or missing when unknown."""
        ...


class NoNutritionSource:
    """Used when no USDA key is set: every lookup falls back to Claude's estimate."""

    async def lookup_many(self, names: Sequence[str]) -> dict[str, Nutrients | None]:
        return {}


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

    async def search(self, query: str) -> list[FdcFood]:
        """The top results with calories and protein. [] when none match or USDA fails."""
        key = nutrient_key(query)
        if key not in self._cache:
            found = await self._search(key)
            if found is None:
                return []
            self._cache[key] = found
        return self._cache[key]

    async def _search(self, query: str) -> list[FdcFood] | None:
        try:
            resp = await self._client.get(
                FDC_SEARCH_URL,
                params={
                    "api_key": self._api_key,
                    "query": query,
                    # Generic foods, not branded products.
                    "dataType": "Foundation,SR Legacy",
                    "pageSize": SEARCH_RESULTS,
                },
            )
            resp.raise_for_status()
        except httpx.HTTPError as e:
            # Not cached, so a later search can try again.
            logger.warning("USDA search failed for %r: %s", query, e)
            return None
        foods = (fdc_food(f) for f in resp.json().get("foods", []))
        return [f for f in foods if f is not None]


class NutritionMatcher(Protocol):
    async def match(
        self, names: list[str], search: Callable[[str], Awaitable[list[FdcFood]]]
    ) -> dict[str, FdcFood | None]: ...


class MatchedNutrition:
    """USDA values for ingredients, with Claude picking each one's USDA entry.

    The first search hit is often the wrong food ("garlic" can come back as garlic powder), so
    a fast model searches, reads the results and searches again until it finds the raw food.
    Matches are cached by name for the life of the worker, across plans.
    """

    def __init__(self, usda: UsdaNutrition, matcher: NutritionMatcher, timeout: float) -> None:
        self._usda = usda
        self._matcher = matcher
        self._timeout = timeout
        self._cache: dict[str, Nutrients | None] = {}

    async def lookup_many(self, names: Sequence[str]) -> dict[str, Nutrients | None]:
        keys = list(dict.fromkeys(nutrient_key(n) for n in names if n.strip()))
        new = [k for k in keys if k not in self._cache]
        if new:
            try:
                async with asyncio.timeout(self._timeout):
                    matches = await self._matcher.match(new, self._usda.search)
            except Exception:
                # Claude's estimates cover the plan; nothing is cached, so the next plan retries.
                logger.exception("USDA matching failed for %d ingredients", len(new))
            else:
                for key in new:
                    food = matches.get(key)
                    self._cache[key] = food.nutrients if food else None
                    logger.info(
                        "USDA match %r -> %s",
                        key,
                        f"{food.fdc_id} {food.description}" if food else None,
                    )
        return {k: self._cache.get(k) for k in keys}
