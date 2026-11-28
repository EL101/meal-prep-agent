"""Daily refresh of grocery prices from the BLS Average Price Data API.

BLS publishes average prices once a month (with the CPI report, around mid-month). Plan jobs
call `refresh_if_stale` first, so prices are fetched at most once a day, only on days someone
makes a plan, in one API request (every catalog series fits in a single call). This works the
same with or without the arq worker. If BLS is down, plans use the last prices saved.
"""

import logging
from dataclasses import dataclass
from datetime import UTC, datetime, timedelta

import httpx
from sqlalchemy.ext.asyncio import AsyncSession

from app.repositories.grocery_price import GroceryPriceRepository
from app.services.pricing import bls_items

logger = logging.getLogger(__name__)

BLS_API_URL = "https://api.bls.gov/publicAPI/{version}/timeseries/data/"
# Keyless (v1) calls take up to 25 series, keyed (v2) calls up to 50.
_MAX_SERIES = {"v1": 25, "v2": 50}


REFRESH_EVERY = timedelta(days=1)


class PriceFetchError(Exception):
    pass


@dataclass(frozen=True)
class LatestPrice:
    period: str  # "2026-10"
    unit_price_cents: int


def parse_bls_response(payload: dict) -> dict[str, LatestPrice]:
    """Series id -> its newest monthly value, skipping series with no data."""
    if payload.get("status") != "REQUEST_SUCCEEDED":
        raise PriceFetchError("; ".join(payload.get("message") or ["BLS request failed"]))
    latest: dict[str, LatestPrice] = {}
    for series in payload.get("Results", {}).get("series", []):
        points = [
            p
            for p in series.get("data", [])
            if p.get("period", "").startswith("M")
            and p.get("period") != "M13"  # M13 is an annual average
            and p.get("value") not in (None, "", "-")
        ]
        if not points:
            continue
        p = max(points, key=lambda p: (p["year"], p["period"]))
        latest[series["seriesID"]] = LatestPrice(
            f"{p['year']}-{p['period'][1:]}", round(float(p["value"]) * 100)
        )
    return latest


async def fetch_bls_prices(
    series_ids: list[str], api_key: str, client: httpx.AsyncClient
) -> dict[str, LatestPrice]:
    version = "v2" if api_key else "v1"
    latest: dict[str, LatestPrice] = {}
    step = _MAX_SERIES[version]
    year = datetime.now(UTC).year
    for i in range(0, len(series_ids), step):
        # The last two years, so January still finds last year's months.
        body: dict = {
            "seriesid": series_ids[i : i + step],
            "startyear": str(year - 1),
            "endyear": str(year),
        }
        if api_key:
            body["registrationkey"] = api_key
        try:
            resp = await client.post(BLS_API_URL.format(version=version), json=body, timeout=30)
            resp.raise_for_status()
        except httpx.HTTPError as e:
            raise PriceFetchError(f"BLS request failed: {e}") from e
        latest |= parse_bls_response(resp.json())
    return latest


async def refresh_prices(
    session: AsyncSession,
    api_key: str,
    client: httpx.AsyncClient | None = None,
    now: datetime | None = None,
) -> int:
    """Fetch the latest BLS prices for the catalog and save them. Returns how many were saved.

    Raises PriceFetchError if BLS can't be reached; saved prices are left as they were.
    """
    now = now or datetime.now(UTC)
    items = list(bls_items().values())
    async with client or httpx.AsyncClient() as http:
        latest = await fetch_bls_prices([i.series_id for i in items], api_key, http)
    repo = GroceryPriceRepository(session)
    saved = 0
    for item in items:
        price = latest.get(item.series_id)
        if price is None:
            logger.warning("BLS returned no data for %s (%s)", item.key, item.series_id)
            continue
        await repo.save(item.key, item.series_id, price.unit_price_cents, price.period, now)
        saved += 1
    await session.commit()
    logger.info("saved %d of %d BLS prices", saved, len(items))
    return saved


async def refresh_if_stale(
    session: AsyncSession,
    api_key: str,
    client: httpx.AsyncClient | None = None,
    now: datetime | None = None,
) -> None:
    """Refresh prices if the last fetch was over a day ago. Never raises on a BLS failure."""
    now = now or datetime.now(UTC)
    last = await GroceryPriceRepository(session).last_fetched_at()
    if last is not None and last.tzinfo is None:
        last = last.replace(tzinfo=UTC)  # SQLite drops the time zone
    if last is not None and now - last < REFRESH_EVERY:
        return
    # Don't hold the read transaction open through the BLS call.
    await session.rollback()
    try:
        await refresh_prices(session, api_key, client, now)
    except Exception:
        # Prices are never worth failing a plan over: the saved (or seed) prices still work.
        logger.exception("BLS price refresh failed; using the last saved prices")
        await session.rollback()
