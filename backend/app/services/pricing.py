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
import statistics
from collections.abc import Iterable, Mapping
from dataclasses import dataclass
from functools import lru_cache
from importlib import resources

from app.models.grocery_item import GroceryCategory, PriceSource
from app.services.package_sizes import is_weight_or_volume, package_label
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
    # The BLS catalog item it is, if any (see `store_factor`).
    price_key: str | None = None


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
        price_key = item.get("price_key")
        if is_weight_or_volume(unit):
            # The line's amount is a weight ("5 lb" of rice); the label is one package's.
            label = package_label(grams, unit)
        elif unit and not unit[0].isdigit() and count == 1:
            label = unit
        else:
            label = f"{round(grams)} g"
        prices[name_key(item.get("name", ""))] = ReceiptPrice(
            grams=max(1, round(grams)),
            price_cents=max(1, math.ceil(cents / count)),
            label=label[:32],
            price_key=price_key if price_key in bls_items() else None,
        )
    prices.pop("", None)
    return prices


def name_key(name: str) -> str:
    """How ingredient, kitchen item and receipt names are matched: singular words, in order."""
    return " ".join(words(name))


# A store's factor needs this many different BLS items on its receipts, and stays in this range,
# so one odd receipt line (a sale, a misread weight) can't swing every price in a plan.
MIN_FACTOR_ITEMS = 3
FACTOR_RANGE = (0.7, 1.5)


def store_factor(
    prices: Iterable[ReceiptPrice], latest_prices: Mapping[str, int] | None = None
) -> float | None:
    """How the user's store compares with BLS averages, from what they paid there.

    The median, over BLS items on their receipts, of (receipt price per gram) / (BLS price per
    gram). 1.12 means the store runs about 12% above average. None without enough items, or
    when the store is within 3% of average.
    """
    by_key: dict[str, ReceiptPrice] = {}
    for price in prices:
        if price.price_key in bls_items():
            by_key[price.price_key] = price  # The latest price per item wins.
    if len(by_key) < MIN_FACTOR_ITEMS:
        return None
    ratios = []
    for key, price in by_key.items():
        item = bls_items()[key]
        bls = item.package_at((latest_prices or {}).get(key, item.unit_price_cents))
        ratios.append((price.price_cents / price.grams) / (bls.price_cents / bls.grams))
    factor = min(max(statistics.median(ratios), FACTOR_RANGE[0]), FACTOR_RANGE[1])
    return None if abs(factor - 1) < 0.03 else round(factor, 2)


def scaled(package: Package, factor: float | None) -> Package:
    """An average-priced package at the store's prices."""
    if factor is None or package.source not in (PriceSource.BLS, PriceSource.ESTIMATE):
        return package
    return Package(
        grams=package.grams,
        price_cents=max(1, math.ceil(package.price_cents * factor)),
        label=package.label,
        source=package.source,
        category=package.category,
    )
