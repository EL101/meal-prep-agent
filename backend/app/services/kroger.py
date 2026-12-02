"""Kroger API: store search for A3, and shelf prices at a Kroger store for plans.

Uses the client-credentials flow (scope `product.compact`), so no Kroger sign-in is needed.
Prices are the regular shelf price of the first matching product with a readable size;
promotions can end before the user shops, so the budget doesn't count on them.
"""

import logging
import math
import re
import time
from dataclasses import dataclass
from functools import lru_cache

import httpx

from app.config import Settings, get_settings

logger = logging.getLogger(__name__)

API = "https://api.kroger.com/v1"
# Shelf prices change weekly at most; this keeps a plan's retries and the next few plans cheap.
PRICE_TTL_SECONDS = 6 * 3600


class KrogerError(Exception):
    pass


@dataclass(frozen=True)
class KrogerStore:
    location_id: str
    name: str
    chain: str
    address: str


@dataclass(frozen=True)
class KrogerPrice:
    grams: int
    price_cents: int
    label: str
    description: str


# Grams per unit. Fluid units assume the density of water, close enough for groceries.
_UNIT_GRAMS = {
    "oz": 28.3495,
    "ounce": 28.3495,
    "ounces": 28.3495,
    "fl oz": 29.5735,
    "lb": 453.592,
    "lbs": 453.592,
    "pound": 453.592,
    "pounds": 453.592,
    "g": 1.0,
    "gram": 1.0,
    "grams": 1.0,
    "kg": 1000.0,
    "ml": 1.0,
    "l": 1000.0,
    "lt": 1000.0,
    "liter": 1000.0,
    "gal": 3785.41,
    "gallon": 3785.41,
    "qt": 946.353,
    "quart": 946.353,
    "pt": 473.176,
    "pint": 473.176,
}

# Kroger's `size` is free text ("16 oz", "1/2 gal", "1 1/2 lb", "6 ct / 5.3 oz"). The amount
# is a whole number, a decimal, a fraction or a whole number and a fraction. The lookbehind
# keeps a match from starting partway through a number.
_SIZE = re.compile(
    r"(?<![\d./])(?:(\d+)\s*(?:ct|pk|pack|x)\s*/\s*)?"
    r"(\d+\s+\d+/\d+|\d+/\d+|\d+(?:\.\d+)?|\d*\.\d+)\s*"
    r"(fl\.?\s*oz|[a-z]+)\b"
)


def _amount(text: str) -> float:
    """'2' -> 2, '1.5' -> 1.5, '1/2' -> 0.5, '1 1/2' -> 1.5."""
    whole, _, fraction = text.rpartition(" ") if "/" in text else ("", "", text)
    if "/" in fraction:
        num, den = fraction.split("/")
        value = int(num) / int(den) if int(den) else 0.0
    else:
        value = float(fraction)
    return value + (int(whole) if whole.strip() else 0)


def size_grams(size: str) -> int | None:
    """'16 oz' -> 454, '1/2 gal' -> 1893, '12 ct' -> None. Counts have no weight to use."""
    text = size.lower().strip()
    match = _SIZE.search(text)
    if not match:
        return None
    count, amount, unit = match.groups()
    unit = re.sub(r"fl\.?\s*oz", "fl oz", unit)
    per = _UNIT_GRAMS.get(unit)
    if per is None:
        return None
    grams = _amount(amount) * per * (int(count) if count else 1)
    return round(grams) if grams >= 1 else None


def _words(text: str) -> set[str]:
    return {w.rstrip("s") for w in re.findall(r"[a-z]+", text.lower()) if len(w) > 1}


class KrogerClient:
    def __init__(self, client_id: str, client_secret: str, http: httpx.AsyncClient | None = None):
        self._auth = (client_id, client_secret)
        self._http = http
        self._token: str | None = None
        self._token_expires = 0.0
        self._prices: dict[tuple[str, str], tuple[float, KrogerPrice | None]] = {}

    async def _request(self, method: str, url: str, **kwargs) -> dict:
        # A client per call, so the shared KrogerClient works from any event loop (the API's,
        # the worker's, tests'). The token and prices are what's worth keeping.
        try:
            if self._http is not None:
                resp = await self._http.request(method, url, **kwargs)
            else:
                async with httpx.AsyncClient(timeout=10) as http:
                    resp = await http.request(method, url, **kwargs)
            resp.raise_for_status()
            body = resp.json()
        except (httpx.HTTPError, ValueError) as e:
            raise KrogerError(f"{method} {url} failed: {e}") from e
        if not isinstance(body, dict):
            raise KrogerError(f"{method} {url} returned {type(body).__name__}, not an object")
        return body

    async def _access_token(self) -> str:
        if self._token and time.monotonic() < self._token_expires:
            return self._token
        body = await self._request(
            "POST",
            f"{API}/connect/oauth2/token",
            data={"grant_type": "client_credentials", "scope": "product.compact"},
            auth=self._auth,
        )
        if not body.get("access_token"):
            raise KrogerError("token response had no access_token")
        try:
            expires_in = int(body.get("expires_in") or 1800)
        except (TypeError, ValueError):
            expires_in = 1800
        self._token = str(body["access_token"])
        # Refresh a minute early so a token never expires mid-request.
        self._token_expires = time.monotonic() + max(60, expires_in - 60)
        return self._token

    async def _get(self, path: str, params: dict) -> dict:
        token = await self._access_token()
        return await self._request(
            "GET",
            f"{API}{path}",
            params=params,
            headers={"Authorization": f"Bearer {token}", "Accept": "application/json"},
        )

    async def stores_near(self, zip_code: str, limit: int = 10) -> list[KrogerStore]:
        body = await self._get(
            "/locations", {"filter.zipCode.near": zip_code, "filter.limit": limit}
        )
        try:
            return _stores(body)
        except (AttributeError, TypeError, ValueError, KeyError) as e:
            raise KrogerError(f"malformed locations response: {e}") from e

    async def price(self, location_id: str, name: str) -> KrogerPrice | None:
        """The shelf price of one package of `name` at the store, or None if none matches."""
        term = " ".join(name.lower().split())
        key = (location_id, term)
        cached = self._prices.get(key)
        if cached and time.monotonic() - cached[0] < PRICE_TTL_SECONDS:
            return cached[1]
        body = await self._get(
            "/products",
            {"filter.term": term, "filter.locationId": location_id, "filter.limit": 10},
        )
        try:
            found = _best_price(term, body.get("data") or [])
        except (AttributeError, TypeError, ValueError, KeyError) as e:
            raise KrogerError(f"malformed products response: {e}") from e
        self._prices[key] = (time.monotonic(), found)
        return found


def _stores(body: dict) -> list[KrogerStore]:
    stores = []
    for loc in body.get("data") or []:
        addr = loc.get("address") or {}
        line = ", ".join(
            p for p in (addr.get("addressLine1"), addr.get("city"), addr.get("state")) if p
        )
        if loc.get("locationId"):
            stores.append(
                KrogerStore(
                    location_id=str(loc["locationId"]),
                    name=str(loc.get("name") or loc.get("chain") or "Kroger"),
                    chain=str(loc.get("chain") or ""),
                    address=line,
                )
            )
    return stores


def _best_price(term: str, products: list[dict]) -> KrogerPrice | None:
    """The first product whose description has every word of the term, with a price and size."""
    wanted = _words(term)
    for product in products:
        description = str(product.get("description") or "")
        if not wanted <= _words(description):
            continue
        for item in product.get("items") or []:
            regular = float((item.get("price") or {}).get("regular") or 0)
            grams = size_grams(str(item.get("size") or ""))
            if regular > 0 and grams:
                return KrogerPrice(
                    grams=grams,
                    # Round first: 2.49 * 100 is 249.00000000000003 in floating point.
                    price_cents=max(1, math.ceil(round(regular * 100, 4))),
                    label=str(item["size"]).strip(),
                    description=description,
                )
    return None


@lru_cache
def _shared_client(client_id: str, client_secret: str) -> KrogerClient:
    return KrogerClient(client_id, client_secret)


def kroger_client(settings: Settings | None = None) -> KrogerClient | None:
    """One client per process (it caches the token and prices), or None when not set up."""
    settings = settings or get_settings()
    if not settings.kroger_client_id or not settings.kroger_client_secret:
        return None
    return _shared_client(settings.kroger_client_id, settings.kroger_client_secret)
