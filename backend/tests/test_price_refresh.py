import json
from collections.abc import AsyncIterator
from datetime import UTC, datetime, timedelta

import httpx
import pytest
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker, create_async_engine

from app.db import Base
from app.repositories.grocery_price import GroceryPriceRepository
from app.services.price_refresh import (
    PriceFetchError,
    fetch_bls_prices,
    parse_bls_response,
    refresh_if_stale,
    refresh_prices,
)
from app.services.pricing import bls_items

pytestmark = pytest.mark.anyio

NOW = datetime(2026, 11, 28, 20, 0, tzinfo=UTC)


@pytest.fixture
async def session() -> AsyncIterator[AsyncSession]:
    engine = create_async_engine("sqlite+aiosqlite://")
    async with engine.begin() as conn:
        await conn.run_sync(Base.metadata.create_all)
    async with async_sessionmaker(engine, expire_on_commit=False)() as s:
        yield s
    await engine.dispose()


def bls_payload(series_ids: list[str], value: str = "2.50") -> dict:
    return {
        "status": "REQUEST_SUCCEEDED",
        "Results": {
            "series": [
                {
                    "seriesID": sid,
                    "data": [
                        {"year": "2026", "period": "M09", "value": "2.40"},
                        {"year": "2026", "period": "M10", "value": value},
                        {"year": "2025", "period": "M13", "value": "9.99"},
                    ],
                }
                for sid in series_ids
            ]
        },
    }


class FakeBls:
    def __init__(self, value: str = "2.50", fail: bool = False) -> None:
        self.value = value
        self.fail = fail
        self.requests: list[tuple[str, dict]] = []

    def client(self) -> httpx.AsyncClient:
        def handler(request: httpx.Request) -> httpx.Response:
            body = json.loads(request.content)
            self.requests.append((str(request.url), body))
            if self.fail:
                return httpx.Response(503)
            return httpx.Response(200, json=bls_payload(body["seriesid"], self.value))

        return httpx.AsyncClient(transport=httpx.MockTransport(handler))


def test_parse_takes_the_newest_month():
    latest = parse_bls_response(bls_payload(["APU0000708111"]))
    assert latest["APU0000708111"].period == "2026-10"
    assert latest["APU0000708111"].unit_price_cents == 250


def test_parse_skips_series_without_data_and_raises_on_errors():
    payload = {
        "status": "REQUEST_SUCCEEDED",
        "Results": {
            "series": [{"seriesID": "X", "data": [{"year": "2026", "period": "M10", "value": "-"}]}]
        },
    }
    assert parse_bls_response(payload) == {}
    with pytest.raises(PriceFetchError, match="daily threshold"):
        parse_bls_response({"status": "REQUEST_NOT_PROCESSED", "message": ["daily threshold"]})


async def test_keyless_requests_use_v1_in_chunks_of_25():
    bls = FakeBls()
    ids = [f"S{i}" for i in range(30)]
    async with bls.client() as client:
        latest = await fetch_bls_prices(ids, "", client)
    assert len(latest) == 30
    assert [len(body["seriesid"]) for _, body in bls.requests] == [25, 5]
    assert all("/v1/" in url and "registrationkey" not in body for url, body in bls.requests)


async def test_keyed_requests_use_v2_in_one_call():
    bls = FakeBls()
    async with bls.client() as client:
        await fetch_bls_prices([f"S{i}" for i in range(30)], "key123", client)
    ((url, body),) = bls.requests
    assert "/v2/" in url and body["registrationkey"] == "key123"


async def test_refresh_saves_and_updates_prices(session):
    assert await refresh_prices(session, "", FakeBls("2.50").client(), NOW) == len(bls_items())
    prices = await GroceryPriceRepository(session).unit_prices()
    assert prices["white_rice"] == 250

    await refresh_prices(session, "", FakeBls("3.10").client(), NOW)
    assert (await GroceryPriceRepository(session).unit_prices())["white_rice"] == 310


async def test_refresh_if_stale_fetches_at_most_daily(session):
    bls = FakeBls()
    await refresh_if_stale(session, "", bls.client(), NOW)
    await refresh_if_stale(session, "", bls.client(), NOW + timedelta(hours=23))
    assert len(bls.requests) == 1
    await refresh_if_stale(session, "", bls.client(), NOW + timedelta(hours=25))
    assert len(bls.requests) == 2


async def test_a_bls_outage_keeps_the_last_prices(session):
    await refresh_prices(session, "", FakeBls("2.50").client(), NOW)
    # No exception: plans go ahead with the saved prices.
    await refresh_if_stale(session, "", FakeBls(fail=True).client(), NOW + timedelta(days=2))
    assert (await GroceryPriceRepository(session).unit_prices())["white_rice"] == 250
