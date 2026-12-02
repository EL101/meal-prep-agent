import httpx
import pytest

from app.models.grocery_item import GroceryCategory, PriceSource
from app.services.nutrition import (
    FdcFood,
    MatchedNutrition,
    Nutrients,
    UsdaNutrition,
    agrees,
    parse_fdc_food,
)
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
async def test_usda_search_caches_and_survives_errors():
    calls = []

    def handler(request: httpx.Request) -> httpx.Response:
        calls.append(request.url.params["query"])
        if request.url.params["query"] == "broken":
            return httpx.Response(500)
        return httpx.Response(
            200,
            json={
                "foods": [
                    {"fdcId": 1, "description": "No nutrients", "foodNutrients": []},
                    {
                        "fdcId": 2,
                        "description": "Rice, white, raw",
                        "foodNutrients": [
                            {"nutrientId": 1008, "value": 360},
                            {"nutrientId": 1003, "value": 6.6},
                        ],
                    },
                ]
            },
        )

    usda = UsdaNutrition("key", httpx.AsyncClient(transport=httpx.MockTransport(handler)))
    rice = FdcFood(2, "Rice, white, raw", Nutrients(360.0, 6.6))
    assert await usda.search("White  Rice") == [rice]
    assert await usda.search("white rice") == [rice]
    # A failed search isn't cached, so it's tried again.
    assert await usda.search("broken") == []
    assert await usda.search("broken") == []
    assert calls == ["white rice", "broken", "broken"]


@pytest.mark.parametrize(
    ("found", "estimate", "ok"),
    [
        (Nutrients(250, 26), Nutrients(200, 23), True),
        # Jerky-like numbers for raw steak.
        (Nutrients(410, 33), Nutrients(190, 23), False),
        # Garlic powder for fresh garlic.
        (Nutrients(331, 17), Nutrients(149, 6), False),
        # Chicken with no protein.
        (Nutrients(165, 0), Nutrients(165, 31), False),
        # Herbs: far apart as a ratio, but only a few kcal.
        (Nutrients(23, 3), Nutrients(50, 3), True),
    ],
)
def test_agrees_flags_matches_far_from_the_estimate(found, estimate, ok):
    assert agrees(found, estimate) is ok


class FakeMatcher:
    def __init__(self, picks: dict[str, FdcFood | None], fail: bool = False) -> None:
        self.picks = picks
        self.fail = fail
        self.calls: list[list[str]] = []

    async def match(self, names, search):
        self.calls.append(names)
        if self.fail:
            raise RuntimeError("down")
        return {n: self.picks.get(n) for n in names}


@pytest.mark.anyio
async def test_matched_nutrition_caches_matches_but_not_failures():
    steak = FdcFood(7, "Beef, strip loin, raw", Nutrients(180, 22))
    usda = UsdaNutrition("key")
    matcher = FakeMatcher({"ny strip steak": steak})
    source = MatchedNutrition(usda, matcher, timeout=5)
    found = await source.lookup_many(["NY strip steak", "Mystery", "ny  strip steak"])
    assert found == {"ny strip steak": steak.nutrients, "mystery": None}
    await source.lookup_many(["NY strip steak", "Mystery", "Onions"])
    assert matcher.calls == [["ny strip steak", "mystery"], ["onions"]]

    broken = MatchedNutrition(usda, FakeMatcher({}, fail=True), timeout=5)
    assert await broken.lookup_many(["onions"]) == {"onions": None}
    assert await broken.lookup_many(["onions"]) == {"onions": None}
    assert len(broken._matcher.calls) == 2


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
