"""Grocery prices: BLS average prices, with Claude's estimate for anything BLS doesn't cover.

Prices are per whole package (a 2 lb bag of rice), since that's what the receipt shows.
Receipt prices (from kitchen scans) and Kroger shelf prices take precedence over these; see
`PlanGenerator._store_packages`.

`app/data/bls_prices.json` is the catalog: which BLS series each item maps to and its package
size. Its prices are only a seed. The live prices come from the BLS API, refreshed daily into
the `grocery_prices` table (see `price_refresh`), and override the seed wherever they exist.
"""

import json
import math
from collections.abc import Iterable, Mapping
from dataclasses import dataclass
from functools import lru_cache
from importlib import resources

from app.models.grocery_item import GroceryCategory, PriceSource
from app.services.recipe_checks import words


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
        return self.package_at(self.unit_price_cents)

    def package_at(self, unit_price_cents: int) -> Package:
        return Package(
            grams=max(1, round(self.unit_grams * self.package_units)),
            price_cents=max(1, math.ceil(unit_price_cents * self.package_units)),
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
    latest_prices: Mapping[str, int] | None = None,
) -> Package:
    """The BLS package when the key is known, otherwise Claude's estimate.

    `latest_prices` maps item keys to the latest fetched BLS unit price, in cents; items
    missing from it use the catalog's seed price.
    """
    item = bls_items().get(price_key or "")
    if item is not None:
        return item.package_at((latest_prices or {}).get(item.key, item.unit_price_cents))
    return Package(
        grams=max(1, round(est_grams)),
        price_cents=max(1, est_price_cents),
        label=est_label.strip() or f"{round(est_grams)} g",
        source=PriceSource.ESTIMATE,
        category=category,
    )


@dataclass(frozen=True)
class ReceiptPrice:
    """What one package cost on the user's receipt."""

    grams: int
    price_cents: int
    label: str


def receipt_prices(items: Iterable[Mapping]) -> dict[str, ReceiptPrice]:
    """Receipt lines from scans, keyed by `name_key`, for lines with a price and a weight.

    A line that paid for several packages is split into the price of one. When the same food
    is on two receipts, the later one wins.
    """
    prices: dict[str, ReceiptPrice] = {}
    for item in items:
        cents = item.get("price_cents")
        grams = item.get("package_grams")
        if item.get("source") != PriceSource.RECEIPT or not cents or not grams:
            continue
        count = item.get("package_count") or 1
        unit = (item.get("unit") or "").strip()
        prices[name_key(item.get("name", ""))] = ReceiptPrice(
            grams=max(1, round(grams)),
            price_cents=max(1, math.ceil(cents / count)),
            label=(unit if unit and not unit[0].isdigit() and count == 1 else f"{round(grams)} g")[
                :32
            ],
        )
    prices.pop("", None)
    return prices


def name_key(name: str) -> str:
    """How ingredient, kitchen item and receipt names are matched: singular words, in order."""
    return " ".join(words(name))
