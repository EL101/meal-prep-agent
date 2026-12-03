import json
from pathlib import Path

import httpx
import pytest

from app.services.measures import Portion, parse_portions, unit_key, usda_grams_per_unit
from app.services.nutrition import FdcFood, MatchedNutrition, MatchResult, Nutrients, UsdaNutrition

# Real FoodData Central responses (GET /fdc/v1/foods?format=full), trimmed to their portions.
FOODS = {
    f["fdcId"]: f
    for f in json.loads((Path(__file__).parent / "data" / "fdc_portions.json").read_text())
}
RICE_SR = FOODS[169756]  # Rice, white, long-grain, regular, raw (SR Legacy)
RICE_FOUNDATION = FOODS[2512381]  # Same rice in Foundation: only a serving size
EGG = FOODS[171287]
GARLIC = FOODS[169230]
OLIVE_OIL = FOODS[748608]  # Foundation: "100 milliliter" weighs 90.7 g
OIL_BLEND = FOODS[167737]  # SR Legacy: "teaspoon", "tablespoon"
ONION = FOODS[170000]
RED_ONION = FOODS[790577]  # Foundation: the unit is "Onion"
SOY_SAUCE = FOODS[174277]
CHEDDAR = FOODS[328637]  # Foundation: "slice", and "cup" with "shredded"
BANANA = FOODS[173944]
BROCCOLI = FOODS[170379]


def test_units_are_normalized():
    assert unit_key("Tablespoons") == "tbsp"
    assert unit_key("cloves") == "clove"
    assert unit_key("fl. oz") == "fl oz"
    assert unit_key("cups") == "cup"
    assert unit_key("tomatoes") == "tomato"


def test_portions_are_read_per_one_unit():
    assert parse_portions(RICE_SR) == (Portion("cup", "cup", 185.0),)
    # Serving sizes aren't measures.
    assert parse_portions(RICE_FOUNDATION) == ()
    assert ("clove", 3.0) in {(p.unit, p.grams) for p in parse_portions(GARLIC)}
    assert [(p.unit, round(p.grams, 3)) for p in parse_portions(OLIVE_OIL)] == [("ml", 0.907)]
    assert {(p.unit, p.grams) for p in parse_portions(CHEDDAR)} == {("slice", 17.0), ("cup", 105.0)}
    assert ("onion", 197.0) in {(p.unit, p.grams) for p in parse_portions(RED_ONION)}
    # "0.5 cup, chopped or diced" is 88 g a cup.
    assert ("cup", 88.0) in {(p.unit, p.grams) for p in parse_portions(BROCCOLI)}
    # Search results carry measures as text.
    found = parse_portions(
        {"foodMeasures": [{"disseminationText": "1/2 cup, chopped", "gramWeight": 80}]}
    )
    assert [(p.unit, p.grams) for p in found] == [("cup", 160.0)]
    assert parse_portions({"foodPortions": [{"modifier": "cup", "gramWeight": 0}]}) == ()


@pytest.mark.parametrize(
    ("unit", "name", "estimate", "food", "expected"),
    [
        # The unit USDA lists.
        ("cup", "white rice", 180, RICE_SR, 185.0),
        ("tbsp", "soy sauce", 15, SOY_SAUCE, 16.0),
        ("tbsp", "olive oil", 14, OIL_BLEND, 14.0),
        ("slice", "cheddar cheese", 20, CHEDDAR, 17.0),
        ("clove", "garlic", 5, GARLIC, 3.0),
        # Another volume, through teaspoons: a tbsp of rice from USDA's cup, and a tbsp of
        # olive oil from its weight per milliliter.
        ("tbsp", "white rice", 12, RICE_SR, 11.6),
        ("tbsp", "olive oil", 14, OLIVE_OIL, 13.4),
        # A count of the food itself: the size closest to Claude's estimate.
        ("egg", "eggs", 50, EGG, 50.0),
        ("egg", "eggs", 57, EGG, 56.0),
        ("onion", "yellow onion", 150, ONION, 150.0),
        ("onion", "red onion", 150, RED_ONION, 197.0),
        ("banana", "bananas", 120, BANANA, 118.0),
        # Several cups of broccoli: the one closest to the estimate.
        ("cup", "broccoli florets", 90, BROCCOLI, 91.0),
        # No such measure: keep the estimate.
        ("cup", "white rice", 185, RICE_FOUNDATION, None),
        ("can", "black beans", 425, RICE_SR, None),
        ("tortilla", "flour tortillas", 45, RICE_SR, None),
        # Fixed weights never use USDA.
        ("lb", "white rice", 454, RICE_SR, None),
        # Far from the estimate: likely a different form of the food.
        ("cup", "white rice", 30, RICE_SR, None),
    ],
)
def test_usda_grams_per_unit(unit, name, estimate, food, expected):
    assert usda_grams_per_unit(unit, name, estimate, parse_portions(food)) == expected


@pytest.mark.anyio
async def test_portions_are_fetched_in_batches_and_cached():
    calls = []

    def handler(request: httpx.Request) -> httpx.Response:
        ids = request.url.params["fdcIds"].split(",")
        calls.append(ids)
        if "1" in ids:
            return httpx.Response(500)
        return httpx.Response(200, json=[RICE_SR, EGG])

    usda = UsdaNutrition("key", httpx.AsyncClient(transport=httpx.MockTransport(handler)))
    found = await usda.portions([169756, 171287])
    assert found[169756] == (Portion("cup", "cup", 185.0),)
    assert len(found[171287]) == 6
    assert await usda.portions([169756]) == {169756: found[169756]}
    assert len(calls) == 1
    # A failed request isn't cached.
    assert await usda.portions([1]) == {}
    assert await usda.portions([1]) == {}
    assert len(calls) == 3


class OneMatch:
    def __init__(self, food: FdcFood) -> None:
        self.food = food

    async def match(self, names, search):
        return MatchResult({n: self.food for n in names}, True)


@pytest.mark.anyio
async def test_lookups_carry_the_matched_foods_measures():
    def handler(request: httpx.Request) -> httpx.Response:
        return httpx.Response(200, json=[RICE_SR])

    usda = UsdaNutrition("key", httpx.AsyncClient(transport=httpx.MockTransport(handler)))
    rice = FdcFood(169756, "Rice, white, raw", Nutrients(360, 6.6))
    lookup = await MatchedNutrition(usda, OneMatch(rice)).lookup_many(["White rice"], timeout=5)
    assert lookup.portions == {"white rice": (Portion("cup", "cup", 185.0),)}


def usda_with(search_results: list[dict]) -> UsdaNutrition:
    """USDA answering one search and the portions of the trimmed real foods."""

    def handler(request: httpx.Request) -> httpx.Response:
        if request.url.path.endswith("/search"):
            return httpx.Response(200, json={"foods": search_results})
        ids = [int(i) for i in request.url.params["fdcIds"].split(",")]
        return httpx.Response(200, json=[FOODS[i] for i in ids if i in FOODS])

    return UsdaNutrition("key", httpx.AsyncClient(transport=httpx.MockTransport(handler)))


def result(fdc_id: int, description: str) -> dict:
    nutrients = [{"nutrientId": 1008, "value": 100}, {"nutrientId": 1003, "value": 5}]
    return {"fdcId": fdc_id, "description": description, "foodNutrients": nutrients}


@pytest.mark.anyio
async def test_foundation_entries_without_measures_borrow_the_sr_legacy_ones():
    usda = usda_with(
        [
            result(2512381, "Rice, white, long grain, unenriched, raw"),
            # A different form of the food never lends its measures.
            result(171287, "Rice, white, long grain, unenriched, raw, cooked"),
            result(169756, "Rice, white, long-grain, regular, raw, unenriched"),
        ]
    )
    rice = FdcFood(2512381, "Rice, white, long grain, unenriched, raw", Nutrients(360, 6.6))
    lookup = await MatchedNutrition(usda, OneMatch(rice)).lookup_many(["White rice"], timeout=5)
    assert lookup.portions == {"white rice": (Portion("cup", "cup", 185.0),)}

    # No similar entry: no measures, so Claude's estimate stays.
    alone = usda_with([result(2512381, "Rice, white, long grain, unenriched, raw")])
    lookup = await MatchedNutrition(alone, OneMatch(rice)).lookup_many(["White rice"], timeout=5)
    assert lookup.portions == {}
