"""Grocery prices: BLS average prices, with Claude's estimate for anything BLS doesn't cover.

Prices are per whole package (a 2 lb bag of rice), since that's what the receipt shows.
Kroger and receipt prices come in later PRs and will take precedence over these.
"""

import json
import math
from dataclasses import dataclass
from functools import lru_cache
from importlib import resources

from app.models.grocery_item import GroceryCategory, PriceSource


@dataclass(frozen=True)
class Package:
    """The smallest package a store sells an ingredient in, and what it costs."""

    grams: int
    price_cents: int
    label: str
    source: PriceSource
    category: GroceryCategory


@dataclass(frozen=True)
class BlsItem:
    key: str
    name: str
    series_id: str
    unit: str
    unit_grams: float
    unit_price_cents: int
    package_units: float
    package_label: str
    category: GroceryCategory

    @property
    def package(self) -> Package:
        return Package(
            grams=max(1, round(self.unit_grams * self.package_units)),
            price_cents=max(1, math.ceil(self.unit_price_cents * self.package_units)),
            label=self.package_label,
            source=PriceSource.BLS,
            category=self.category,
        )


@lru_cache
def bls_items() -> dict[str, BlsItem]:
    """The bundled BLS table, keyed by item key (e.g. "white_rice")."""
    raw = json.loads(resources.files("app.data").joinpath("bls_prices.json").read_text())
    return {
        item["key"]: BlsItem(**{**item, "category": GroceryCategory(item["category"])})
        for item in raw["items"]
    }


def bls_catalog() -> list[str]:
    """`key: name` lines, so Claude can tag ingredients that have a BLS price."""
    return [f"{item.key}: {item.name}" for item in bls_items().values()]


def package_for(
    price_key: str | None,
    *,
    est_grams: float,
    est_price_cents: int,
    est_label: str,
    category: GroceryCategory,
) -> Package:
    """The BLS package when the key is known, otherwise Claude's estimate."""
    item = bls_items().get(price_key or "")
    if item is not None:
        return item.package
    return Package(
        grams=max(1, round(est_grams)),
        price_cents=max(1, est_price_cents),
        label=est_label.strip() or f"{round(est_grams)} g",
        source=PriceSource.ESTIMATE,
        category=category,
    )
