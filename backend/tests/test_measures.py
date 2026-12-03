import httpx
import pytest

from app.services.measures import Portion, parse_portions, unit_key, usda_grams_per_unit
from app.services.nutrition import FdcFood, MatchedNutrition, MatchResult, Nutrients, UsdaNutrition

# Shapes of FoodData Central's full food format.
SR_LEGACY_RICE = {
    "fdcId": 169756,
    "description": "Rice, white, long-grain, regular, raw, unenriched",
    "foodPortions": [
        {
            "measureUnit": {"name": "undetermined"},
            "modifier": "cup",
            "amount": 1,
            "gramWeight": 185,
        },
    ],
}
SR_LEGACY_EGG = {
    "fdcId": 171287,
    "description": "Egg, whole, raw, fresh",
    "foodPortions": [
        {
            "measureUnit": {"name": "undetermined"},
            "modifier": "large",
            "amount": 1,
            "gramWeight": 50,
        },
        {
            "measureUnit": {"name": "undetermined"},
            "modifier": "medium",
            "amount": 1,
            "gramWeight": 44,
        },
        {
            "measureUnit": {"name": "undetermined"},
            "modifier": "extra large",
            "amount": 1,
            "gramWeight": 56,
        },
        {
            "measureUnit": {"name": "undetermined"},
            "modifier": "cup (4.86 large eggs)",
            "amount": 1,
            "gramWeight": 243,
        },
    ],
}
FOUNDATION_OIL = {
    "fdcId": 748608,
    "description": "Oil, olive, extra virgin",
    "foodPortions": [
        {"measureUnit": {"name": "tablespoon"}, "value": 1, "gramWeight": 13.5},
        {"measureUnit": {"name": "cup"}, "amount": 0.5, "gramWeight": 108},
    ],
}
GARLIC = {
    "fdcId": 169230,
    "description": "Garlic, raw",
    "foodPortions": [
        {
            "measureUnit": {"name": "undetermined"},
            "modifier": "cloves",
            "amount": 3,
            "gramWeight": 9,
        },
        {
            "measureUnit": {"name": "undetermined"},
            "modifier": "tsp",
            "amount": 1,
            "gramWeight": 2.8,
        },
    ],
}


def test_units_are_normalized():
    assert unit_key("Tablespoons") == "tbsp"
    assert unit_key("cloves") == "clove"
    assert unit_key("fl. oz") == "fl oz"
    assert unit_key("cups") == "cup"
    assert unit_key("tomatoes") == "tomato"


def test_portions_are_read_per_one_unit():
    assert parse_portions(SR_LEGACY_RICE) == (Portion("cup", "cup", 185.0),)
    assert {(p.unit, p.grams) for p in parse_portions(FOUNDATION_OIL)} == {
        ("tbsp", 13.5),
        ("cup", 216.0),
    }
    assert ("clove", 3.0) in {(p.unit, p.grams) for p in parse_portions(GARLIC)}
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
        ("cup", "white rice", 180, SR_LEGACY_RICE, 185.0),
        # Another volume, from USDA's cup.
        ("tbsp", "white rice", 12, SR_LEGACY_RICE, 11.6),
        ("tbsp", "olive oil", 14, FOUNDATION_OIL, 13.5),
        # A count of the food itself: the size closest to Claude's estimate.
        ("egg", "eggs", 50, SR_LEGACY_EGG, 50.0),
        ("egg", "eggs", 57, SR_LEGACY_EGG, 56.0),
        ("clove", "garlic", 5, GARLIC, 3.0),
        # No such measure: keep the estimate.
        ("can", "black beans", 425, SR_LEGACY_RICE, None),
        ("tortilla", "flour tortillas", 45, SR_LEGACY_RICE, None),
        # Fixed weights never use USDA.
        ("lb", "white rice", 454, SR_LEGACY_RICE, None),
        # Far from the estimate: likely a different form of the food.
        ("cup", "white rice", 30, SR_LEGACY_RICE, None),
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
        return httpx.Response(200, json=[SR_LEGACY_RICE, SR_LEGACY_EGG])

    usda = UsdaNutrition("key", httpx.AsyncClient(transport=httpx.MockTransport(handler)))
    found = await usda.portions([169756, 171287])
    assert found[169756] == (Portion("cup", "cup", 185.0),)
    assert len(found[171287]) == 4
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
        return httpx.Response(200, json=[SR_LEGACY_RICE])

    usda = UsdaNutrition("key", httpx.AsyncClient(transport=httpx.MockTransport(handler)))
    rice = FdcFood(169756, "Rice, white, raw", Nutrients(360, 6.6))
    lookup = await MatchedNutrition(usda, OneMatch(rice)).lookup_many(["White rice"], timeout=5)
    assert lookup.portions == {"white rice": (Portion("cup", "cup", 185.0),)}
