"""Calories and protein per 100 g of an ingredient, from USDA FoodData Central.

Claude also estimates both for every ingredient it writes; those estimates are used only
when USDA has no match or no API key is set.
"""

import logging
from dataclasses import dataclass
from typing import Protocol

import httpx

logger = logging.getLogger(__name__)

FDC_SEARCH_URL = "https://api.nal.usda.gov/fdc/v1/foods/search"
# FoodData Central nutrient ids. Foundation foods often report energy only as Atwater
# factors (2047, 2048) rather than 1008.
_ENERGY_IDS = (1008, 2048, 2047)
_PROTEIN_ID = 1003


@dataclass(frozen=True)
class Nutrients:
    kcal_per_100g: float
    protein_g_per_100g: float


class NutritionSource(Protocol):
    async def lookup(self, name: str) -> Nutrients | None: ...


class NoNutritionSource:
    """Used when no USDA key is set: every lookup falls back to Claude's estimate."""

    async def lookup(self, name: str) -> Nutrients | None:
        return None


def parse_fdc_food(food: dict) -> Nutrients | None:
    """Pull kcal and protein per 100 g out of one FoodData Central search result."""
    values = {n.get("nutrientId"): n.get("value") for n in food.get("foodNutrients", [])}
    kcal = next((values[i] for i in _ENERGY_IDS if values.get(i) is not None), None)
    protein = values.get(_PROTEIN_ID)
    if kcal is None or protein is None:
        return None
    return Nutrients(float(kcal), float(protein))


class UsdaNutrition:
    """FoodData Central search, cached per ingredient name for the life of the worker."""

    def __init__(self, api_key: str, client: httpx.AsyncClient | None = None) -> None:
        self._api_key = api_key
        self._client = client or httpx.AsyncClient(timeout=10)
        self._cache: dict[str, Nutrients | None] = {}

    async def lookup(self, name: str) -> Nutrients | None:
        key = " ".join(name.lower().split())
        if key not in self._cache:
            self._cache[key] = await self._search(key)
        return self._cache[key]

    async def _search(self, query: str) -> Nutrients | None:
        try:
            resp = await self._client.get(
                FDC_SEARCH_URL,
                params={
                    "api_key": self._api_key,
                    "query": query,
                    # Generic foods, not branded products.
                    "dataType": "Foundation,SR Legacy",
                    "pageSize": 3,
                },
            )
            resp.raise_for_status()
        except httpx.HTTPError as e:
            logger.warning("USDA lookup failed for %r: %s", query, e)
            return None
        for food in resp.json().get("foods", []):
            nutrients = parse_fdc_food(food)
            if nutrients is not None:
                return nutrients
        return None
