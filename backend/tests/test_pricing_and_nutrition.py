import httpx
import pytest

from app.models.grocery_item import GroceryCategory, PriceSource
from app.services.nutrition import Nutrients, UsdaNutrition, parse_fdc_food
from app.services.pricing import bls_catalog, bls_items, package_for


def test_bls_table_loads_with_sane_packages():
    items = bls_items()
    assert "white_rice" in items and "eggs" in items
    for item in items.values():
        assert item.series_id.startswith("APU0000")
        package = item.package
        assert package.grams > 0 and package.price_cents > 0
        assert package.source == PriceSource.BLS
    assert "white_rice: Rice, white, long grain, uncooked" in bls_catalog()


def test_bls_package_price_is_unit_price_times_package_size():
    rice = bls_items()["white_rice"]
    assert rice.package.grams == round(rice.unit_grams * 2)
    assert rice.package.price_cents == rice.unit_price_cents * 2


def test_unknown_items_use_claudes_estimate():
    package = package_for(
        "not_a_key",
        est_grams=425,
        est_price_cents=129,
        est_label="15 oz can",
        category=GroceryCategory.PANTRY_AND_FROZEN,
    )
    assert (package.grams, package.price_cents, package.label, package.source) == (
        425,
        129,
        "15 oz can",
        PriceSource.ESTIMATE,
    )
    assert package_for(None, est_grams=0, est_price_cents=0, est_label="", category="produce").grams


def test_parse_fdc_food_prefers_energy_in_kcal():
    food = {
        "foodNutrients": [
            {"nutrientId": 1003, "value": 31.0},
            {"nutrientId": 2047, "value": 170.0},
            {"nutrientId": 1008, "value": 165.0},
        ]
    }
    assert parse_fdc_food(food) == Nutrients(165.0, 31.0)
    assert parse_fdc_food(
        {"foodNutrients": [{"nutrientId": 2048, "value": 120}, {"nutrientId": 1003, "value": 2}]}
    ) == Nutrients(120.0, 2.0)
    assert parse_fdc_food({"foodNutrients": [{"nutrientId": 1003, "value": 2}]}) is None


@pytest.mark.anyio
async def test_usda_lookup_caches_and_survives_errors():
    calls = []

    def handler(request: httpx.Request) -> httpx.Response:
        calls.append(request.url.params["query"])
        if request.url.params["query"] == "broken":
            return httpx.Response(500)
        return httpx.Response(
            200,
            json={
                "foods": [
                    {"foodNutrients": []},
                    {
                        "foodNutrients": [
                            {"nutrientId": 1008, "value": 130},
                            {"nutrientId": 1003, "value": 2.7},
                        ]
                    },
                ]
            },
        )

    usda = UsdaNutrition("key", httpx.AsyncClient(transport=httpx.MockTransport(handler)))
    assert await usda.lookup("White  Rice") == Nutrients(130.0, 2.7)
    assert await usda.lookup("white rice") == Nutrients(130.0, 2.7)
    assert await usda.lookup("broken") is None
    assert calls == ["white rice", "broken"]


def test_latest_fetched_price_overrides_the_seed():
    rice = bls_items()["white_rice"]
    kwargs = {
        "est_grams": 1,
        "est_price_cents": 1,
        "est_label": "",
        "category": "pantry_and_frozen",
    }
    assert package_for("white_rice", **kwargs).price_cents == rice.unit_price_cents * 2
    fresh = package_for("white_rice", latest_prices={"white_rice": 300}, **kwargs)
    assert fresh.price_cents == 600 and fresh.grams == rice.package.grams
