"""Package sizes for receipt lines, read from the item codes printed on the receipt.

Claude guesses each receipt line's package weight from its name, which is often off ("RICE"
could be 2 lb or 20). Most receipts also print the item's UPC, so the scan job looks each one
up: Open Food Facts first (free, no key), then USDA FoodData Central's branded foods (needs
`USDA_API_KEY`). A found size replaces the guess. Lines whose code has no match, or a size far
from the guess (a store-brand code reused, a misread digit), keep the guess and A2 asks the
user to check it ("Rice, about 5 lb?").

Lookups are best effort: any failure or timeout just means the line keeps Claude's guess.
Each scan logs how many lines matched, so the hit rate can be watched.
"""

import asyncio
import logging
import re
from collections import Counter, OrderedDict
from collections.abc import Sequence
from dataclasses import dataclass
from typing import Protocol

import httpx

from app.models.inventory_scan import Doubt
from app.services.kroger import size_grams
from app.services.stores import store_key

logger = logging.getLogger(__name__)

OFF_PRODUCT_URL = "https://world.openfoodfacts.org/api/v2/product/{code}.json"
FDC_SEARCH_URL = "https://api.nal.usda.gov/fdc/v1/foods/search"
# Open Food Facts asks API clients to name themselves.
USER_AGENT = "MealPrepAgent/1.0"

# A found size more than this many times off Claude's guess is likely the wrong product.
ODD_RATIO = 3.0
# Sizes outside this range (grams) are bad data.
MIN_GRAMS = 5
MAX_GRAMS = 50_000
# Barcodes remembered per process, newest kept.
CACHE_SIZE = 5000
# Seconds all of a scan's lookups may take, and lookups run at once.
LOOKUP_SECONDS = 20.0
CONCURRENT_LOOKUPS = 5


class SizeSource:
    """Where a receipt line's package size came from. Saved on the item as `size_source`."""

    OPEN_FOOD_FACTS = "open_food_facts"
    USDA = "usda"
    # The line had a code, but no lookup found a usable size: Claude's guess, asked on A2.
    GUESS = "guess"
    # A size was found but far from Claude's guess: Claude's guess, asked on A2.
    ODD = "odd"
    # The lookup failed or timed out: Claude's guess, not asked.
    UNCHECKED = "unchecked"
    # No item code on the line (produce, receipts that don't print them): Claude's guess.
    NO_CODE = "no_code"


@dataclass(frozen=True)
class PackageSize:
    grams: int
    source: str  # SizeSource.OPEN_FOOD_FACTS or SizeSource.USDA
    # Liquids are sold by volume; the size is in ml, counted as grams.
    liquid: bool = False


class SizeLookupError(Exception):
    """A lookup couldn't finish (an outage, a rate limit, lookups off): not the same as "no
    match", so the line keeps Claude's guess without asking the user."""


class PackageSizeSource(Protocol):
    async def lookup(self, codes: Sequence[str]) -> PackageSize | None:
        """The size of the product with any of these GTINs (most likely first), or None when
        no source has one. Raises SizeLookupError when it couldn't check."""
        ...


class NoPackageSizes:
    """Used when lookups are off: every line keeps Claude's guess, without asking."""

    async def lookup(self, codes: Sequence[str]) -> PackageSize | None:
        raise SizeLookupError("package size lookups are off")


# --- Item codes -------------------------------------------------------------------------


def check_digit(digits: str) -> str:
    """The GS1 check digit for a code without one (UPC-A from 11 digits, EAN-13 from 12)."""
    total = sum(int(d) * (3 if i % 2 == 0 else 1) for i, d in enumerate(reversed(digits)))
    return str((10 - total % 10) % 10)


def _valid(code: str) -> bool:
    return len(code) in (8, 12, 13, 14) and check_digit(code[:-1]) == code[-1]


def _upc_e_to_a(code: str) -> str | None:
    """The UPC-A an 8-digit UPC-E stands for (both share the check digit), or None."""
    if code[0] not in "01":
        return None
    x = code[1:7]
    last = x[5]
    if last in "012":
        body = x[0:2] + last + "0000" + x[2:5]
    elif last == "3":
        body = x[0:3] + "00000" + x[3:5]
    elif last == "4":
        body = x[0:4] + "00000" + x[4]
    else:
        body = x[0:5] + "0000" + last
    upc = code[0] + body + code[7]
    return upc if _valid(upc) else None


def _in_store(gtin: str) -> bool:
    """Codes a store makes up itself: random-weight items with the price in the code (UPC
    number system 2, EAN 20-29) and in-store numbers (UPC number system 4). No database has
    them, and the receipt already prints what was bought. As GTIN-13s: 02, 04 and 2."""
    return gtin.startswith(("02", "04", "2"))


def gtin_candidates(printed: str | None, store_name: str | None = None) -> list[str]:
    """The GTIN-13s a printed receipt code could be, most likely first. [] for no usable code.

    Receipts print UPCs several ways. Walmart prints 12 digits with a leading 0 and no check
    digit (001740010951 is UPC 017400109516); others print the full UPC-A, an EAN-13, or the
    code without its check digit or leading zeros. Both readings are tried, the likelier one
    first. Small packages carry 8-digit codes (UPC-E or EAN-8), used when their check digit
    is right. Produce PLUs (4011), other short store numbers, and codes stores make up for
    weighed items are skipped.
    """
    digits = re.sub(r"\D", "", printed or "")
    candidates: list[str] = []
    if len(digits) == 8:
        upc_a = _upc_e_to_a(digits)
        candidates += [c for c in (upc_a, digits if _valid(digits) else None) if c]
    elif 10 <= len(digits) <= 14:
        printed_whole = [digits] if _valid(digits) else []
        # Printed without its check digit: the 11 (UPC) or 12 (EAN) digits before it.
        computed = []
        significant = digits.lstrip("0")
        if len(significant) <= 11:
            upc = significant.rjust(11, "0")
            computed.append(upc + check_digit(upc))
        elif len(significant) == 12:
            computed.append(significant + check_digit(significant))
        # Walmart never prints the check digit, so its codes are read that way first. Others
        # usually print the whole code; a code that fails its check can't be whole.
        if store_key(store_name) == "walmart":
            candidates = computed + printed_whole
        else:
            candidates = printed_whole + computed
        # Or the whole code with its leading zero dropped.
        if not printed_whole and _valid(digits.rjust(12, "0")):
            candidates.append(digits.rjust(12, "0"))
    gtins = [c.lstrip("0").rjust(13, "0") for c in candidates if len(c.lstrip("0")) <= 13]
    return [g for g in dict.fromkeys(gtins) if _valid(g) and not _in_store(g)]


# --- Lookups ----------------------------------------------------------------------------


def _usable(grams: float | None) -> int | None:
    if grams is None or not MIN_GRAMS <= grams <= MAX_GRAMS:
        return None
    return round(grams)


def parse_off_product(body: dict) -> PackageSize | None:
    """The net size in an Open Food Facts product response, or None."""
    if body.get("status") != 1 or not isinstance(body.get("product"), dict):
        return None
    product = body["product"]
    unit = str(product.get("product_quantity_unit") or "g").lower()
    try:
        amount = float(product.get("product_quantity"))
    except (TypeError, ValueError):
        amount = None
    if amount is not None and unit in ("g", "ml"):
        grams = _usable(amount)
        liquid = unit == "ml"
    else:
        # Older entries only have the free-text size, e.g. "80 oz" or "1.89 L".
        text = str(product.get("quantity") or "")
        grams = _usable(size_grams(text))
        liquid = bool(re.search(r"\b(ml|l|fl\.?\s*oz|gal|qt|pt)\b", text.lower()))
    return PackageSize(grams, SizeSource.OPEN_FOOD_FACTS, liquid) if grams else None


def parse_fdc_branded(body: dict, gtin: str) -> PackageSize | None:
    """The package size of the branded food with this GTIN in an FDC search response."""
    for food in body.get("foods") or []:
        code = re.sub(r"\D", "", str(food.get("gtinUpc") or ""))
        if not code or code.lstrip("0") != gtin.lstrip("0"):
            continue
        # e.g. "80 oz/2.27 kg" or "1.89 L"
        text = str(food.get("packageWeight") or "")
        for part in text.split("/"):
            grams = _usable(size_grams(part))
            if grams:
                liquid = bool(re.search(r"\b(ml|l|fl\.?\s*oz|gal|qt|pt)\b", part.lower()))
                return PackageSize(grams, SizeSource.USDA, liquid)
    return None


class BarcodePackageSizes:
    """Open Food Facts, then USDA branded foods. The last `CACHE_SIZE` GTINs are cached."""

    def __init__(self, usda_api_key: str, http: httpx.AsyncClient | None = None) -> None:
        self._usda_api_key = usda_api_key
        self._http = http
        self._cache: OrderedDict[str, PackageSize | None] = OrderedDict()

    def _remember(self, gtin: str, size: PackageSize | None) -> None:
        self._cache[gtin] = size
        self._cache.move_to_end(gtin)
        while len(self._cache) > CACHE_SIZE:
            self._cache.popitem(last=False)

    async def lookup(self, codes: Sequence[str]) -> PackageSize | None:
        # A client per call, so a shared instance works from any event loop (see KrogerClient).
        if self._http is not None:
            return await self._lookup(self._http, codes)
        async with httpx.AsyncClient(timeout=8, headers={"User-Agent": USER_AGENT}) as http:
            return await self._lookup(http, codes)

    async def _lookup(self, http: httpx.AsyncClient, codes: Sequence[str]) -> PackageSize | None:
        checked_all = True
        for gtin in codes:
            if gtin in self._cache:
                self._cache.move_to_end(gtin)
                if self._cache[gtin]:
                    return self._cache[gtin]
                continue
            found, complete = await self._off(http, gtin)
            if found is None and self._usda_api_key:
                found, usda_complete = await self._usda(http, gtin)
                complete = complete and usda_complete
            # "Not found" is kept only when every source answered, so an outage doesn't stick.
            if found is not None or complete:
                self._remember(gtin, found)
            if found is not None:
                return found
            checked_all = checked_all and complete
        if not checked_all:
            raise SizeLookupError("a size source didn't answer")
        return None

    async def _off(self, http: httpx.AsyncClient, gtin: str) -> tuple[PackageSize | None, bool]:
        try:
            resp = await http.get(
                OFF_PRODUCT_URL.format(code=gtin),
                params={"fields": "product_quantity,product_quantity_unit,quantity"},
                headers={"User-Agent": USER_AGENT},
            )
            if resp.status_code == 404:
                return None, True
            resp.raise_for_status()
            return parse_off_product(resp.json()), True
        except (httpx.HTTPError, ValueError) as e:
            logger.warning("Open Food Facts lookup failed for %s: %s", gtin, _why(e))
            return None, False

    async def _usda(self, http: httpx.AsyncClient, gtin: str) -> tuple[PackageSize | None, bool]:
        try:
            # The key goes in a header, so it never shows up in a logged URL.
            resp = await http.get(
                FDC_SEARCH_URL,
                params={"query": gtin.lstrip("0"), "dataType": "Branded", "pageSize": 5},
                headers={"X-Api-Key": self._usda_api_key},
            )
            resp.raise_for_status()
            return parse_fdc_branded(resp.json(), gtin), True
        except (httpx.HTTPError, ValueError) as e:
            logger.warning("USDA branded lookup failed for %s: %s", gtin, _why(e))
            return None, False


def _why(e: Exception) -> str:
    """An HTTP failure for the log, without its URL (which can hold a key)."""
    if isinstance(e, httpx.HTTPStatusError):
        return f"HTTP {e.response.status_code}"
    return type(e).__name__


# --- Applying sizes to a scan's items ---------------------------------------------------


def package_label(grams: float, unit: str | None) -> str:
    """One package's size for the grocery list, e.g. "5 lb", "80 oz" or "0.5 gal"."""
    unit = " ".join((unit or "").lower().replace(".", "").split())
    amount, label_unit = size_text(grams, unit in _VOLUMES)
    return f"{amount:g} {label_unit}"


def size_text(grams: float, liquid: bool = False) -> tuple[float, str]:
    """A total weight as A2 shows it: (5.0, 'lb'), (12.0, 'oz'), (0.5, 'gal'), (32.0, 'fl oz')."""
    if liquid:
        if grams >= 1890:
            return round(grams / 3785.41 * 4) / 4 or 0.25, "gal"
        return float(max(1, round(grams / 29.5735))), "fl oz"
    if grams >= 454:
        return round(grams / 453.592 * 4) / 4, "lb"
    return max(0.5, round(grams / 28.3495 * 2) / 2), "oz"


def is_weight_or_volume(unit: str | None) -> bool:
    unit = " ".join((unit or "").lower().replace(".", "").split())
    return unit in _WEIGHTS or unit in _VOLUMES


def _is_odd(found: int, guess: float | None) -> bool:
    if not guess:
        return False
    return found > guess * ODD_RATIO or found * ODD_RATIO < guess


_WEIGHTS = {"oz", "ounce", "ounces", "lb", "lbs", "pound", "pounds", "g", "kg"}
_VOLUMES = {"fl oz", "gal", "gallon", "gallons", "qt", "quart", "pt", "pint", "l", "liter", "ml"}
_CONTAINERS = {
    "bag", "bags", "box", "boxes", "jar", "jars", "can", "cans", "pack", "packs", "package",
    "packages", "pkg", "tub", "tubs", "container", "containers", "loaf", "loaves", "block",
    "blocks",
}  # fmt: skip
# Usually drinks, sold by volume, but not always (a bottle of ketchup is sold by weight).
_LIQUID_CONTAINERS = {"bottle", "bottles", "carton", "cartons", "jug", "jugs"}


def _unit(item: dict) -> str:
    return " ".join((item.get("unit") or "").lower().replace(".", "").split())


def _counts_packages(item: dict) -> bool:
    """True when the line's amount is packages or a weight, so a size can replace it: "1 bag"
    of rice becomes "5 lb". Not for counts of things inside a package, like 12 eggs."""
    unit = _unit(item)
    if unit in _WEIGHTS or unit in _VOLUMES or unit in _CONTAINERS or unit in _LIQUID_CONTAINERS:
        return True
    quantity = item.get("quantity")
    return not unit and quantity in (None, item.get("package_count") or 1)


def _set_size(item: dict, grams: float, liquid: bool) -> None:
    if _counts_packages(item):
        total = grams * (item.get("package_count") or 1)
        item["quantity"], item["unit"] = size_text(total, liquid or _unit(item) in _VOLUMES)


def _ask_size(item: dict, note: str) -> None:
    """Show the line on A2 as "Rice, about 5 lb?" with Claude's guessed size to confirm.

    Not for a line that already has a weight or volume (the receipt printed it), a count of
    things inside the package, or a bottle or carton, which could be a weight or a volume.
    """
    unit = _unit(item)
    if (
        not _counts_packages(item)
        or unit in _WEIGHTS
        or unit in _VOLUMES
        or unit in _LIQUID_CONTAINERS
    ):
        return
    _set_size(item, item["package_grams"], False)
    if item["sure"]:
        item["sure"] = False
        item["doubt"] = Doubt.SIZE
        item["alternatives"] = None
        item["note"] = note


async def apply_package_sizes(
    items: list[dict],
    sizes: PackageSizeSource,
    store_name: str | None,
    scan_label: object = "",
    timeout: float = LOOKUP_SECONDS,
) -> Counter:
    """Look up each receipt line's printed code and set its package size. Changes `items`.

    A found size sets `package_grams` (which receipt prices use) and the line's amount: the
    package size times how many were bought. Lines with a code but no usable size ask the user
    on A2; lines whose lookup couldn't finish keep Claude's guess. Returns how many lines got
    each `SizeSource`, which is also logged.
    """
    lines = [i for i in items if i.get("price_cents") is not None]
    for item in lines:
        item["size_source"] = SizeSource.NO_CODE
    coded = [(i, gtin_candidates(i.get("upc"), store_name)) for i in lines]
    coded = [(i, codes) for i, codes in coded if codes]
    # Only lines whose lookup finished are here; a missing line couldn't be checked.
    found: dict[int, PackageSize | None] = {}
    limit = asyncio.Semaphore(CONCURRENT_LOOKUPS)

    async def one(n: int, codes: list[str]) -> None:
        async with limit:
            try:
                found[n] = await sizes.lookup(codes)
            except SizeLookupError:
                pass
            except Exception:
                logger.exception("package size lookup failed for %s", codes)

    if coded:
        tasks = [asyncio.ensure_future(one(n, codes)) for n, (_, codes) in enumerate(coded)]
        _, pending = await asyncio.wait(tasks, timeout=timeout)
        for task in pending:
            task.cancel()
        if pending:
            logger.warning("scan %s: %d size lookups timed out", scan_label, len(pending))

    for n, (item, _) in enumerate(coded):
        size = found.get(n)
        guess = item.get("package_grams")
        if n not in found:
            item["size_source"] = SizeSource.UNCHECKED
        elif size is None:
            item["size_source"] = SizeSource.GUESS
            if guess:
                _ask_size(item, "We couldn’t find this package’s size. Check it.")
        elif _is_odd(size.grams, guess):
            item["size_source"] = SizeSource.ODD
            logger.info(
                "scan %s: %r barcode size %d g is far from the guess %s g",
                scan_label,
                item["name"],
                size.grams,
                guess,
            )
            _ask_size(item, "Its barcode gave an unusual size. Check it.")
        else:
            item["size_source"] = size.source
            item["package_grams"] = size.grams
            _set_size(item, size.grams, size.liquid)

    counts = Counter(item["size_source"] for item in lines)
    if lines:
        matched = counts[SizeSource.OPEN_FOOD_FACTS] + counts[SizeSource.USDA]
        logger.info(
            "scan %s receipt sizes: %d/%d coded lines matched (open_food_facts=%d usda=%d "
            "odd=%d no_match=%d unchecked=%d); %d lines without a code",
            scan_label,
            matched,
            len(coded),
            counts[SizeSource.OPEN_FOOD_FACTS],
            counts[SizeSource.USDA],
            counts[SizeSource.ODD],
            counts[SizeSource.GUESS],
            counts[SizeSource.UNCHECKED],
            counts[SizeSource.NO_CODE],
        )
    return counts
