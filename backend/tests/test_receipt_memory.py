import math
import uuid
from datetime import UTC, datetime, timedelta

import pytest
from sqlalchemy import select

from app.config import Settings
from app.models.inventory_scan import InventoryScan
from app.models.receipt_price import SavedReceiptPrice
from app.services.kitchen_ai import KitchenScanResult
from app.services.plan_generation import PlanGenerator
from app.services.pricing import ReceiptPrice, bls_items, store_factor
from app.services.receipt_memory import prune_receipt_prices
from app.services.stores import store_key, store_label
from tests.conftest import make_token
from tests.plan_fakes import FakeDrafter, FakeNutrition
from tests.test_auth import auth
from tests.test_plans import plan_body
from tests.test_scans import FakeReader, item, run_plan_jobs, scan


@pytest.fixture
def token(settings) -> str:
    # These tests make several plans in a week.
    user_id = uuid.uuid4()
    settings.unlimited_plan_user_ids = [user_id]
    return make_token(sub=user_id)


@pytest.mark.parametrize(
    "name, key, label",
    [
        ("TRADER JOE'S #552 BROOKLYN NY", "trader joes", "Trader Joe's"),
        ("Trader Joes", "trader joes", "Trader Joe's"),
        ("WAL-MART SUPERCENTER #1234", "walmart", "Walmart"),
        ("WM SUPERCENTER", "walmart", "Walmart"),
        ("WHOLEFDS MKT 10230", "whole foods", "Whole Foods"),
        ("Kroger, Main St", "kroger", "Kroger"),
        ("HEB #12", "heb", "H-E-B"),
        ("Food 4 Less", "food 4 less", "Food 4 Less"),
        ("Giant Eagle", "giant eagle", "Giant Eagle"),
        ("JOE'S CORNER MARKET 22 MAIN ST", "joes corner", "Joe's Corner Market"),
        ("Fresh 4-You #12", "fresh 4 you", "Fresh 4-You"),
        ("FRESH 4 YOU 0123", "fresh 4 you", "Fresh 4 You"),
        ("Fresh Corner-12", "fresh corner", "Fresh Corner"),
        ("FRESH CORNER#12 MAIN ST", "fresh corner", "Fresh Corner"),
    ],
)
def test_store_key_matches_receipts_to_typed_stores(name, key, label):
    assert store_key(name) == key
    assert store_label(name) == label
    # A suggestion picked from the label finds the same receipt prices.
    assert store_key(label) == key


def test_store_key_of_nothing_is_empty():
    assert store_key(None) == store_key("") == ""


def _rows(client, **where):
    async def read():
        async with client.sessionmaker() as session:
            q = select(SavedReceiptPrice).filter_by(**where).order_by(SavedReceiptPrice.name_key)
            return list((await session.execute(q)).scalars())

    return client.portal.call(read)


def _user_id(client, scan_id: str) -> uuid.UUID:
    async def read():
        async with client.sessionmaker() as session:
            return (await session.get(InventoryScan, uuid.UUID(scan_id))).user_id

    return client.portal.call(read)


def _add_rows(client, rows: list[SavedReceiptPrice]) -> None:
    async def write():
        async with client.sessionmaker() as session:
            session.add_all(rows)
            await session.commit()

    client.portal.call(write)


def _plan(client, token, generator=None, **overrides) -> dict:
    resp = client.post("/plans", json=plan_body(**overrides), headers=auth(token))
    assert resp.status_code == 202, resp.text
    run_plan_jobs(client, generator or PlanGenerator(FakeDrafter(), FakeNutrition(), Settings()))
    plan = client.get(f"/plans/{resp.json()['id']}", headers=auth(token)).json()
    assert plan["status"] == "ready", plan["error"]
    return plan


def _bought(plan, name):
    return next(g for g in plan["grocery_items"] if g["name"] == name and not g["in_kitchen"])


def test_a_finished_scan_saves_its_receipt_prices(client, token):
    body = scan(client, token)
    rows = _rows(client, scan_id=uuid.UUID(body["id"]))
    # Only priced receipt lines with a weight: not the fridge's spinach or salsa.
    assert [(r.name_key, r.store_key, r.price_cents, r.package_grams) for r in rows] == [
        ("chicken breast", "kroger", 899, 680),
        ("egg", "kroger", 420, 600),
    ]
    assert rows[0].user_id == _user_id(client, body["id"])


def test_a_failed_scan_saves_nothing(client, token):
    scan(client, token, FakeReader(RuntimeError("boom")))
    assert _rows(client) == []


def test_a_later_plan_at_the_same_store_uses_remembered_prices(client, token):
    scan(client, token)
    # No scan_ids: the price comes from the receipt scanned earlier at Kroger.
    plan = _plan(client, token, store={"name": "kroger"})
    chicken = _bought(plan, "Chicken breast")
    assert chicken["price_source"] == "receipt"
    assert chicken["price_cents"] % 899 == 0
    # A plan at another store doesn't.
    other = _plan(client, token, store={"name": "Aldi"})
    assert _bought(other, "Chicken breast")["price_source"] == "bls"


def test_prices_older_than_60_days_are_skipped_and_pruned(client, token):
    body = scan(client, token)
    user_id = _user_id(client, body["id"])
    old = datetime.now(UTC) - timedelta(days=61)

    async def age():
        async with client.sessionmaker() as session:
            for row in (await session.execute(select(SavedReceiptPrice))).scalars():
                row.bought_at = old
            await session.commit()

    client.portal.call(age)
    _add_rows(
        client,
        [
            SavedReceiptPrice(
                user_id=user_id,
                scan_id=uuid.UUID(body["id"]),
                store_key="kroger",
                name_key="white rice",
                package_grams=907,
                price_cents=199,
                label="2 lb",
                bought_at=datetime.now(UTC) - timedelta(days=59),
            )
        ],
    )
    plan = _plan(client, token)
    assert _bought(plan, "Chicken breast")["price_source"] == "bls"
    assert _bought(plan, "White rice")["price_source"] == "receipt"

    async def prune():
        async with client.sessionmaker() as session:
            return await prune_receipt_prices(session)

    assert client.portal.call(prune) == 2
    assert [r.name_key for r in _rows(client)] == ["white rice"]


def test_a_receipt_without_a_store_takes_the_store_of_its_plan(client, token):
    reader = FakeReader(
        KitchenScanResult(
            items=[item("Chicken breast", price_cents=899, package_grams=680)], store_name=None
        )
    )
    body = scan(client, token, reader)
    assert [r.store_key for r in _rows(client)] == [""]
    _plan(client, token, store={"name": "Joe's Corner Market"}, scan_ids=[body["id"]])
    assert [r.store_key for r in _rows(client)] == ["joes corner"]
    # So the next plan there remembers it.
    plan = _plan(client, token, store={"name": "JOE'S CORNER MARKET"})
    assert _bought(plan, "Chicken breast")["price_source"] == "receipt"


def _receipt(key: str, factor: float) -> ReceiptPrice:
    pkg = bls_items()[key].package
    return ReceiptPrice(
        grams=pkg.grams, price_cents=round(pkg.price_cents * factor), label="x", price_key=key
    )


def test_store_factor_is_the_median_over_bls_items():
    prices = [_receipt("eggs", 1.1), _receipt("milk", 1.2), _receipt("butter", 1.4)]
    assert store_factor(prices) == pytest.approx(1.2, abs=0.01)
    # Too few items, or not BLS items, says nothing.
    assert store_factor(prices[:2]) is None
    assert store_factor([ReceiptPrice(500, 300, "x")] * 5) is None
    # Within 3% of average is average; extremes are capped.
    assert store_factor([_receipt(k, 1.01) for k in ("eggs", "milk", "butter")]) is None
    assert store_factor([_receipt(k, 3) for k in ("eggs", "milk", "butter")]) == 1.5
    # The latest fetched BLS prices are what it compares against.
    latest = {k: bls_items()[k].unit_price_cents * 2 for k in ("eggs", "milk", "butter")}
    assert store_factor(prices, latest) == pytest.approx(0.7)


def test_a_store_factor_scales_average_prices(client, token):
    body = scan(client, token)
    user_id = _user_id(client, body["id"])
    _add_rows(
        client,
        [
            SavedReceiptPrice(
                user_id=user_id,
                scan_id=uuid.UUID(body["id"]),
                store_key="kroger",
                name_key=key,
                price_key=key,
                package_grams=r.grams,
                price_cents=r.price_cents,
                label="x",
            )
            for key in ("milk", "butter", "sugar")
            for r in [_receipt(key, 1.2)]
        ],
    )
    plan = _plan(client, token)
    rice = _bought(plan, "White rice")
    assert rice["price_source"] == "bls"
    seed = bls_items()["white_rice"].package.price_cents
    assert rice["price_cents"] % math.ceil(seed * 1.2) == 0
    # Receipt prices aren't scaled.
    assert _bought(plan, "Chicken breast")["price_cents"] % 899 == 0
    assert any("20% higher" in note for note in plan["notes"])


def test_store_suggestions_put_receipt_stores_first(client, token):
    reader = FakeReader(
        KitchenScanResult(
            items=[item("Milk", price_cents=399, package_grams=3900)],
            store_name="TRADER JOE'S #552",
        )
    )
    scan(client, token, reader)
    scan(client, token)  # Kroger
    resp = client.get("/stores/suggestions", headers=auth(token))
    assert resp.status_code == 200
    stores = resp.json()["stores"]
    assert stores[0] == {"name": "Kroger", "has_receipt_prices": True}
    assert stores[1] == {"name": "Trader Joe's", "has_receipt_prices": True}
    names = [s["name"] for s in stores]
    assert len(names) == len(set(names))
    assert (
        "Walmart" in names
        and not next(s for s in stores if s["name"] == "Walmart")["has_receipt_prices"]
    )
    assert client.get("/stores/suggestions").status_code == 401
