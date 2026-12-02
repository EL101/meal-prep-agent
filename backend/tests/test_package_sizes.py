import asyncio
import logging

import httpx
import pytest

from app.config import Settings
from app.services.kitchen_ai import KitchenScanResult
from app.services.package_sizes import (
    BarcodePackageSizes,
    PackageSize,
    SizeSource,
    apply_package_sizes,
    gtin_candidates,
    parse_fdc_branded,
    parse_off_product,
)
from app.services.scan import run_scan_job
from tests.test_auth import auth
from tests.test_scans import FakeReader, item, token, upload  # noqa: F401

RICE = "0017400109516"  # Mahatma Jasmine Rice, 80 oz


@pytest.mark.parametrize(
    ("printed", "store", "expected"),
    [
        # Walmart: a leading 0 and no check digit.
        ("001740010951", "Walmart", [RICE]),
        ("001740010951", None, [RICE]),
        # The full UPC-A, or as an EAN-13.
        ("017400109516", None, [RICE]),
        (RICE, None, [RICE]),
        ("0 17400 10951 6", "Kroger", [RICE]),
        # Produce PLUs and store item numbers aren't barcodes.
        ("4011", None, []),
        ("123456", None, []),
        (None, None, []),
    ],
)
def test_gtin_candidates(printed, store, expected):
    assert gtin_candidates(printed, store) == expected


def test_eleven_digits_could_be_missing_either_end():
    # Without its check digit, or without its leading zero: both are tried.
    assert gtin_candidates("17400109516") == ["0174001095164", RICE]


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
        assert request.url.params["api_key"] == "k"
        assert request.url.params["dataType"] == "Branded"
        return httpx.Response(
            200, json={"foods": [{"gtinUpc": "017400109516", "packageWeight": "5 lb"}]}
        )

    sizes = BarcodePackageSizes("k", _client(handler))
    assert asyncio.run(sizes.lookup([RICE])) == PackageSize(2268, SizeSource.USDA)
    assert asyncio.run(sizes.lookup([RICE])) == PackageSize(2268, SizeSource.USDA)
    assert calls == ["world.openfoodfacts.org", "api.nal.usda.gov"]


def test_no_usda_without_a_key_and_outages_are_not_cached():
    calls = []

    def handler(request: httpx.Request) -> httpx.Response:
        calls.append(request.url.host)
        return httpx.Response(503)

    sizes = BarcodePackageSizes("", _client(handler))
    assert asyncio.run(sizes.lookup([RICE])) is None
    assert asyncio.run(sizes.lookup([RICE])) is None
    assert calls == ["world.openfoodfacts.org"] * 2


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
    bananas = line("bananas", None, 1100, quantity=2.4, unit="lb")
    fridge = line("salsa", None, None) | {"source": "fridge", "price_cents": None}
    items = [rice, oats, beans, eggs, bananas, fridge]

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
    # No code: as Claude read it.
    assert bananas["size_source"] == "no_code" and bananas["quantity"] == 2.4 and bananas["sure"]
    assert fridge["size_source"] is None
    assert counts == {"open_food_facts": 1, "odd": 1, "guess": 2, "no_code": 1}
    assert "scan s1 receipt sizes: 1/4 coded lines matched" in caplog.text


def test_slow_lookups_keep_the_guess():
    rice = line("rice", RICE, 900)
    sizes = FakeSizes({RICE: PackageSize(2268, SizeSource.OPEN_FOOD_FACTS)}, delay=5)
    asyncio.run(apply_package_sizes([rice], sizes, None, timeout=0.05))
    assert rice["size_source"] == "guess" and rice["package_grams"] == 900
    assert rice["doubt"] == "size" and (rice["quantity"], rice["unit"]) == (2.0, "lb")


def test_a_scan_reads_sizes_from_barcodes(client, token):  # noqa: F811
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
    body = client.get(f"/scans/{resp.json()['id']}", headers=auth(token)).json()
    jasmine, rice = body["items"]
    assert (jasmine["quantity"], jasmine["unit"], jasmine["sure"]) == (5.0, "lb", True)
    assert (rice["quantity"], rice["unit"], rice["doubt"]) == (5.0, "lb", "size")
    assert "upc" not in jasmine
