import asyncio
import logging
import uuid

import httpx
import pytest

from app.config import Settings
from app.models.inventory_scan import InventoryScan
from app.models.receipt_price import SavedReceiptPrice
from app.schemas.plan import InventoryItem
from app.services.kitchen_ai import KitchenScanResult
from app.services.package_sizes import (
    CACHE_SIZE,
    BarcodePackageSizes,
    NoPackageSizes,
    PackageSize,
    SizeSource,
    apply_package_sizes,
    gtin_candidates,
    parse_fdc_branded,
    parse_off_product,
)
from app.services.plan_generation import PlanGenerator
from app.services.pricing import receipt_prices
from app.services.receipt_memory import confirmed_scan_items
from app.services.scan import run_scan_job
from tests.plan_fakes import FakeDrafter, FakeNutrition
from tests.test_auth import auth
from tests.test_plans import plan_body
from tests.test_receipt_memory import _rows, token  # noqa: F401
from tests.test_scans import FakeReader, item, run_plan_jobs, upload

RICE = "0017400109516"  # Mahatma Jasmine Rice, 80 oz
COKE = "0049000006346"  # Coca-Cola 12 oz can, printed as UPC-E 04963406


@pytest.mark.parametrize(
    ("printed", "store", "expected"),
    [
        # Walmart prints a leading 0 and no check digit, however its name reads.
        ("001740010951", "Walmart", [RICE]),
        ("001740010951", "WAL-MART SUPERCENTER #12", [RICE]),
        ("001740010951", None, [RICE]),
        # A whole UPC-A or EAN-13 is tried as printed first, then as if it had no check digit.
        ("017400109516", None, [RICE, "0174001095164"]),
        (RICE, None, [RICE, "0174001095164"]),
        ("0 17400 10951 6", "Kroger", [RICE, "0174001095164"]),
        # At Walmart the other way round.
        ("017400109516", "WM SUPERCENTER", ["0174001095164", RICE]),
        # 11 digits: no check digit, or no leading zero.
        ("17400109516", None, ["0174001095164", RICE]),
        # 8 digits: UPC-E expanded to its UPC-A, or an EAN-8, when the check digit is right.
        ("04963406", None, [COKE]),
        ("96385074", None, ["0000096385074"]),
        ("96385075", None, []),
        # Codes stores make up: weighed items (UPC 2, EAN 20-29) and in-store (UPC 4).
        ("201234005990", None, []),
        ("2101234005999", None, []),
        # Produce PLUs and store item numbers aren't barcodes.
        ("4011", None, []),
        ("123456789", None, []),
        (None, None, []),
    ],
)
def test_gtin_candidates(printed, store, expected):
    assert gtin_candidates(printed, store) == expected


def test_parse_off_product():
    body = {
        "status": 1,
        "product": {
            "product_quantity": 2267.96185,
            "product_quantity_unit": "g",
            "quantity": "80 oz",
        },
    }
    assert parse_off_product(body) == PackageSize(2268, SizeSource.OPEN_FOOD_FACTS)
    milk = {"status": 1, "product": {"product_quantity": "1893", "product_quantity_unit": "ml"}}
    assert parse_off_product(milk) == PackageSize(1893, SizeSource.OPEN_FOOD_FACTS, liquid=True)
    text_only = {"status": 1, "product": {"quantity": "2 lb"}}
    assert parse_off_product(text_only) == PackageSize(907, SizeSource.OPEN_FOOD_FACTS)
    assert parse_off_product({"status": 0}) is None
    assert parse_off_product({"status": 1, "product": {"quantity": "12 ct"}}) is None
    assert parse_off_product({"status": 1, "product": {"product_quantity": 0}}) is None


def test_parse_fdc_branded_needs_the_same_code():
    body = {
        "foods": [
            {"gtinUpc": "999999999999", "packageWeight": "1 lb"},
            {"gtinUpc": "017400109516", "packageWeight": "80 oz/2.27 kg"},
        ]
    }
    assert parse_fdc_branded(body, RICE) == PackageSize(2268, SizeSource.USDA)
    assert parse_fdc_branded({"foods": [{"gtinUpc": "017400109516"}]}, RICE) is None
    assert parse_fdc_branded({"foods": []}, RICE) is None


def _client(handler) -> httpx.AsyncClient:
    return httpx.AsyncClient(transport=httpx.MockTransport(handler))


def test_open_food_facts_first_then_usda_with_a_cache():
    calls = []

    def handler(request: httpx.Request) -> httpx.Response:
        calls.append(request.url.host)
        if request.url.host == "world.openfoodfacts.org":
            return httpx.Response(404, json={"status": 0})
        # The key goes in a header, never the URL.
        assert request.headers["X-Api-Key"] == "k"
        assert "api_key" not in request.url.params
        assert request.url.params["dataType"] == "Branded"
        return httpx.Response(
            200, json={"foods": [{"gtinUpc": "017400109516", "packageWeight": "5 lb"}]}
        )

    sizes = BarcodePackageSizes("k", _client(handler))
    assert asyncio.run(sizes.lookup([RICE])) == PackageSize(2268, SizeSource.USDA)
    assert asyncio.run(sizes.lookup([RICE])) == PackageSize(2268, SizeSource.USDA)
    assert calls == ["world.openfoodfacts.org", "api.nal.usda.gov"]


def test_not_found_is_none_and_cached():
    calls = []

    def handler(request: httpx.Request) -> httpx.Response:
        calls.append(request.url.host)
        return httpx.Response(404, json={"status": 0})

    sizes = BarcodePackageSizes("", _client(handler))
    assert asyncio.run(sizes.lookup([RICE])) is None
    assert asyncio.run(sizes.lookup([RICE])) is None
    assert calls == ["world.openfoodfacts.org"]


def test_an_outage_is_an_error_not_a_miss_and_isnt_cached(caplog):
    from app.services.package_sizes import SizeLookupError

    calls = []

    def handler(request: httpx.Request) -> httpx.Response:
        calls.append(request.url.host)
        if request.url.host == "api.nal.usda.gov":
            return httpx.Response(429)
        return httpx.Response(404, json={"status": 0})

    sizes = BarcodePackageSizes("secret-key", _client(handler))
    for _ in range(2):
        with pytest.raises(SizeLookupError):
            asyncio.run(sizes.lookup([RICE]))
    assert calls == ["world.openfoodfacts.org", "api.nal.usda.gov"] * 2
    assert "HTTP 429" in caplog.text
    assert "secret-key" not in caplog.text


def test_the_cache_keeps_the_newest_barcodes():
    def handler(request: httpx.Request) -> httpx.Response:
        return httpx.Response(404, json={"status": 0})

    sizes = BarcodePackageSizes("", _client(handler))

    async def fill():
        for n in range(CACHE_SIZE + 10):
            await sizes.lookup([str(n)])

    asyncio.run(fill())
    assert len(sizes._cache) == CACHE_SIZE
    assert "0" not in sizes._cache and str(CACHE_SIZE + 9) in sizes._cache


class FakeSizes:
    def __init__(self, sizes: dict[str, PackageSize | None], delay: float = 0) -> None:
        self.sizes = sizes
        self.delay = delay
        self.looked_up: list[list[str]] = []

    async def lookup(self, codes):
        self.looked_up.append(list(codes))
        await asyncio.sleep(self.delay)
        return next((self.sizes[c] for c in codes if self.sizes.get(c)), None)


def line(name, upc, grams, count=1, quantity=1.0, unit=None, sure=True) -> dict:
    return {
        "name": name,
        "quantity": quantity,
        "unit": unit,
        "sure": sure,
        "doubt": None,
        "alternatives": None,
        "note": "",
        "source": "receipt",
        "price_cents": 999,
        "package_count": count,
        "package_grams": grams,
        "price_key": None,
        "upc": upc,
        "size_source": None,
    }


def test_apply_package_sizes(caplog):
    found = PackageSize(2268, SizeSource.OPEN_FOOD_FACTS)
    sizes = FakeSizes({RICE: found, "0000000000017": PackageSize(9000, SizeSource.USDA)})
    rice = line("rice", "001740010951", 900, count=2, quantity=2)
    # The code has a size, but nowhere near Claude's guess: likely the wrong product.
    oats = line("oats", "0000000000017", 1130, unit="bag")
    beans = line("black beans", "0000000000024", 425, unit="can")
    eggs = line("eggs", "0000000000031", 600, quantity=12)
    # The receipt printed the weight: kept exactly, not asked.
    beef = line("ground beef", "0000000000048", 600, quantity=1.32, unit="lb")
    # A bottle could be sold by weight or volume: kept, not asked.
    juice = line("orange juice", "0000000000055", 1890, unit="carton")
    bananas = line("bananas", None, 1100, quantity=2.4, unit="lb")
    fridge = line("salsa", None, None) | {"source": "fridge", "price_cents": None}
    items = [rice, oats, beans, eggs, beef, juice, bananas, fridge]

    with caplog.at_level(logging.INFO):
        counts = asyncio.run(apply_package_sizes(items, sizes, "Walmart", "s1"))

    # Two 80 oz bags.
    assert rice["package_grams"] == 2268 and (rice["quantity"], rice["unit"]) == (10.0, "lb")
    assert rice["sure"] and rice["size_source"] == "open_food_facts"
    # Unusual size or no match: Claude's guess, asked on A2.
    assert oats["size_source"] == "odd" and oats["package_grams"] == 1130
    assert (oats["quantity"], oats["unit"], oats["doubt"]) == (2.5, "lb", "size")
    assert not oats["sure"]
    assert beans["size_source"] == "guess"
    assert (beans["quantity"], beans["unit"], beans["doubt"]) == (15.0, "oz", "size")
    # A count of things in the package stays a count, and isn't asked.
    assert eggs["size_source"] == "guess" and eggs["quantity"] == 12 and eggs["sure"]
    assert (beef["quantity"], beef["unit"], beef["sure"]) == (1.32, "lb", True)
    assert (juice["quantity"], juice["unit"], juice["sure"]) == (1.0, "carton", True)
    # No code: as Claude read it.
    assert bananas["size_source"] == "no_code" and bananas["quantity"] == 2.4 and bananas["sure"]
    assert fridge["size_source"] is None
    assert counts == {"open_food_facts": 1, "odd": 1, "guess": 4, "no_code": 1}
    assert "scan s1 receipt sizes: 1/6 coded lines matched" in caplog.text


def test_a_found_liquid_is_shown_by_volume():
    milk = line("milk", RICE, 1900, unit="jug")
    sizes = FakeSizes({RICE: PackageSize(1893, SizeSource.OPEN_FOOD_FACTS, liquid=True)})
    asyncio.run(apply_package_sizes([milk], sizes, None))
    assert (milk["quantity"], milk["unit"], milk["sure"]) == (0.5, "gal", True)


@pytest.mark.parametrize("sizes", [NoPackageSizes(), None])
def test_lookups_that_cant_run_keep_the_guess_without_asking(sizes):
    rice = line("rice", RICE, 900)
    asyncio.run(apply_package_sizes([rice], sizes or FakeSizes({}, delay=5), None, timeout=0.05))
    assert rice["size_source"] == "unchecked" and rice["package_grams"] == 900
    assert rice["sure"] and rice["doubt"] is None and rice["quantity"] == 1.0


def test_a_package_label_is_its_size_not_the_bare_unit():
    rice = line("rice", RICE, 2268, count=2, quantity=10, unit="lb")
    jar = line("salsa", None, 450, unit="jar")
    milk = line("milk", None, 1893, quantity=0.5, unit="gal")
    prices = receipt_prices([rice, jar, milk])
    assert prices["rice"].label == "5 lb"
    assert prices["salsa"].label == "jar"
    assert prices["milk"].label == "0.5 gal"


def test_a_guessed_size_is_priced_as_the_user_confirmed_it():
    scan = InventoryScan(id=uuid.uuid4(), items=[])
    rice = line("Rice", None, 2268) | {"sure": False, "doubt": "size", "unit": "lb"}
    beans = line("Black beans", None, 425) | {"sure": False, "doubt": "size", "unit": "oz"}
    eggs = line("Eggs", None, 600, quantity=12)
    scan.items = [rice, beans, eggs]
    inventory = [InventoryItem(name="rice", quantity=2, unit="lb"), InventoryItem(name="Eggs")]
    items = confirmed_scan_items([scan], inventory)
    # Rice takes the confirmed 2 lb; the unconfirmed beans are left out.
    assert [(i["name"], i["package_grams"]) for _, i in items] == [("Rice", 907), ("Eggs", 600)]


def test_a_scan_reads_sizes_from_barcodes_and_prices_wait_for_confirmation(client, token):  # noqa: F811
    reader = FakeReader(
        KitchenScanResult(
            items=[
                item("Jasmine rice", price_cents=1198, package_count=1, package_grams=900,
                     upc="001740010951"),
                item("Rice", price_cents=498, package_count=1, package_grams=2268,
                     upc="000000000017"),
            ],
            store_name="Walmart",
        )
    )  # fmt: skip
    sizes = FakeSizes({RICE: PackageSize(2268, SizeSource.OPEN_FOOD_FACTS)})
    resp = upload(client, token)
    while client.plan_queue.scan_ids:
        client.portal.call(
            run_scan_job,
            client.sessionmaker,
            client.plan_queue.scan_ids.pop(0),
            lambda: reader,
            lambda: client.photo_storage,
            Settings(),
            sizes,
        )
    scan_id = resp.json()["id"]
    body = client.get(f"/scans/{scan_id}", headers=auth(token)).json()
    jasmine, rice = body["items"]
    assert (jasmine["quantity"], jasmine["unit"], jasmine["sure"]) == (5.0, "lb", True)
    assert (rice["quantity"], rice["unit"], rice["doubt"]) == (5.0, "lb", "size")
    assert "upc" not in jasmine
    # Only the barcode-sized line is remembered until the user confirms the other.
    saved = _rows(client, scan_id=uuid.UUID(scan_id))
    assert [(r.name_key, r.package_grams, r.label) for r in saved] == [
        ("jasmine rice", 2268, "5 lb")
    ]

    # The user said the rice is 2 lb on A2; the plan saves it at that size, once.
    for _ in range(2):
        resp = client.post(
            "/plans",
            json=plan_body(inventory=[{"name": "Rice", "quantity": 2, "unit": "lb"}])
            | {"scan_ids": [scan_id], "store": {"name": "Walmart"}},
            headers=auth(token),
        )
        assert resp.status_code == 202, resp.text
        run_plan_jobs(client, PlanGenerator(FakeDrafter(), FakeNutrition(), Settings()))
    saved = _rows(client, scan_id=uuid.UUID(scan_id))
    assert [(r.name_key, r.package_grams, r.price_cents) for r in saved] == [
        ("jasmine rice", 2268, 1198),
        ("rice", 907, 498),
    ]
    assert all(isinstance(r, SavedReceiptPrice) and r.store_key == "walmart" for r in saved)
