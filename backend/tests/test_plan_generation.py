from datetime import date, timedelta

import pytest

from app.config import Settings
from app.schemas.plan import Equipment, PlanRequest
from app.services.nutrition import Nutrients
from app.services.plan_generation import PlanGenerator
from app.services.recipe_ai import InventoryWeight, PlanGenerationError, RequestAnalysis
from tests.plan_fakes import FakeDrafter, FakeNutrition, bowl, bowls_for, ingredient

pytestmark = pytest.mark.anyio

SUNDAY = date(2026, 11, 29)
WEDNESDAY = SUNDAY + timedelta(days=3)


def request(**overrides) -> PlanRequest:
    fields = {
        "budget_cents": 6000,
        "store": {"name": "Kroger, Main St"},
        "daily_kcal": 2200,
        "daily_protein_g": 160,
        "cook_days": ["sun", "wed"],
        "meals_per_day": 3,
        "session_minutes": 90,
        "equipment": ["stovetop", "oven"],
        "restricted_ingredients": ["peanuts"],
        "tz": "America/New_York",
    }
    return PlanRequest(**(fields | overrides))


def generator(drafter=None, nutrition=None, **settings) -> PlanGenerator:
    return PlanGenerator(
        drafter or FakeDrafter(), nutrition or FakeNutrition(), Settings(**settings)
    )


async def test_a_plan_that_fits_first_time():
    drafter = FakeDrafter()
    best, notes = await generator(drafter).generate(request(), SUNDAY)
    assert len(drafter.briefs) == 1
    assert [s.dishes for s in drafter.briefs[0].sessions] == [2, 2]
    assert notes == []
    assert best.within_margin
    assert best.result.total_cents <= 6000 * 0.95
    assert abs(best.result.avg_kcal - 2200) <= 220
    assert abs(best.result.avg_protein_g - 160) <= 16


async def test_never_include_is_expanded_and_sent_to_claude():
    drafter = FakeDrafter()
    await generator(drafter).generate(request(), SUNDAY)
    assert drafter.briefs[0].restricted_terms == ["peanuts", "peanuts butter"]


async def test_restricted_recipes_are_dropped_and_sent_back():
    def with_peanuts(brief):
        recipes = bowls_for(brief)
        recipes[0] = bowl(
            "Satay bowl", SUNDAY, ingredients=[*recipes[0].ingredients, ingredient("peanut", 20)]
        )
        return recipes

    drafter = FakeDrafter([with_peanuts, bowls_for])
    best, _ = await generator(drafter).generate(request(), SUNDAY)
    assert len(drafter.briefs) == 2
    assert any("Satay bowl uses never-include items" in f for f in drafter.briefs[1].feedback)
    assert all("Satay" not in r.name for r in best.recipes)


async def test_a_restricted_recipe_never_ships_even_after_retries():
    def always_peanuts(brief):
        return [
            bowl(f"Peanut bowl {i}", s.cook_day, ingredients=[ingredient("peanuts", 30)])
            for s in brief.sessions
            for i in range(s.dishes)
        ]

    drafter = FakeDrafter([always_peanuts])
    with pytest.raises(PlanGenerationError, match="Couldn't write recipes"):
        await generator(drafter, plan_max_retries=2).generate(request(), SUNDAY)
    assert len(drafter.briefs) == 3  # 1 try + 2 retries


async def test_equipment_and_time_checks():
    def bad(brief):
        recipes = bowls_for(brief)
        recipes[0] = bowl("Air fried", SUNDAY, equipment=[Equipment.AIR_FRYER])
        recipes[2] = bowl("Slow", WEDNESDAY, active_minutes=80)
        return recipes

    drafter = FakeDrafter([bad, bowls_for])
    await generator(drafter).generate(request(), SUNDAY)
    feedback = drafter.briefs[1].feedback
    assert any("Air fried needs equipment" in f for f in feedback)
    assert any("Slow (80 min) was dropped" in f for f in feedback)


async def test_best_under_budget_plan_with_a_note_when_goals_cant_be_met():
    drafter = FakeDrafter()
    best, notes = await generator(drafter).generate(
        request(budget_cents=3000, daily_protein_g=250), SUNDAY
    )
    assert len(drafter.briefs) == 3
    assert best.result.total_cents <= 3000
    assert any(n.startswith("$30 gets you about") and "protein" in n for n in notes)


async def test_never_over_budget():
    drafter = FakeDrafter()
    with pytest.raises(PlanGenerationError, match="Couldn't fit a week of meals under \\$10"):
        await generator(drafter).generate(request(budget_cents=1000), SUNDAY)
    assert "smallest portions" in drafter.briefs[-1].feedback[-1]


async def test_full_budget_used_only_as_a_fallback_with_a_note():
    # Find a budget where 95% is too tight but 100% fits.
    for budget in range(2200, 4000, 50):
        try:
            best, notes = await generator().generate(
                request(budget_cents=budget, daily_kcal=1000, daily_protein_g=0), SUNDAY
            )
        except PlanGenerationError:
            continue
        if not best.within_margin:
            assert best.result.total_cents <= budget
            assert any("less room than usual" in n for n in notes)
            return
        break
    pytest.skip("no budget in range lands between the margin and the full budget")


async def test_dish_count_from_preferences():
    analysis = RequestAnalysis(
        restricted_terms=[],
        dish_count=3,
        staples_on_hand=True,
        taste_notes="",
        inventory=[],
    )
    drafter = FakeDrafter(analysis=analysis)
    best, _ = await generator(drafter).generate(request(restricted_ingredients=[]), SUNDAY)
    assert [s.dishes for s in drafter.briefs[0].sessions] == [1, 2]
    assert len(best.recipes) == 3


async def test_one_cook_day_asks_for_freezer_friendly_dishes():
    drafter = FakeDrafter()
    await generator(drafter).generate(request(cook_days=["sun"], session_minutes=180), SUNDAY)
    (session,) = drafter.briefs[0].sessions
    assert session.needs_freezing and len(session.days) == 7


async def test_usda_nutrition_wins_over_claudes_estimate():
    # Claude estimated 165 kcal and 31 g protein per 100 g; USDA's 120 kcal is close enough.
    base, _ = await generator().generate(request(), SUNDAY)
    nutrition = FakeNutrition({"chicken breast": Nutrients(120, 31)})
    best, _ = await generator(nutrition=nutrition).generate(request(), SUNDAY)
    assert "chicken breast" in nutrition.lookups
    assert best.kcal[0] == base.kcal[0] - 67  # 150 g at 45 kcal per 100 g less, rounded


async def test_usda_matching_shares_one_time_budget_across_drafts():
    gen = generator(nutrition=FakeNutrition(), usda_match_seconds=30)
    gen.match_seconds_left = 0.0
    await gen.generate(request(), SUNDAY)
    assert gen.nutrition.timeouts and set(gen.nutrition.timeouts) == {0.0}
    fresh = generator(nutrition=FakeNutrition(), usda_match_seconds=30)
    await fresh.generate(request(), SUNDAY)
    assert fresh.nutrition.timeouts[0] <= 30


async def test_usda_match_far_from_the_estimate_is_ignored():
    # A match with no protein for chicken is the wrong food: the estimate stands.
    base, _ = await generator().generate(request(), SUNDAY)
    nutrition = FakeNutrition({"chicken breast": Nutrients(165, 0)})
    best, _ = await generator(nutrition=nutrition).generate(request(), SUNDAY)
    assert best.protein[0] == base.protein[0]


async def test_kitchen_items_and_staples_are_free():
    analysis = RequestAnalysis(
        restricted_terms=[],
        dish_count=None,
        staples_on_hand=True,
        taste_notes="",
        inventory=[InventoryWeight(name="Chicken breast", grams=2000)],
    )

    def from_kitchen(brief):
        recipes = bowls_for(brief)
        for r in recipes:
            r.ingredients[0].inventory_name = "chicken breast"
        return recipes

    best, _ = await generator(FakeDrafter([from_kitchen], analysis=analysis)).generate(
        request(restricted_ingredients=[], inventory=[{"name": "chicken breast"}]), SUNDAY
    )
    chicken = next(g for g in best.groceries if g.key == "bls:chicken_breast")
    oil = next(g for g in best.groceries if g.key == "name:olive oil")
    assert chicken.on_hand_grams == 2000
    assert oil.staple
    plain = await generator().generate(request(restricted_ingredients=[]), SUNDAY)
    assert best.result.total_cents < plain[0].result.total_cents


async def test_plans_use_the_latest_fetched_prices():
    seed, _ = await generator().generate(request(), SUNDAY)
    pricier, _ = await generator().generate(request(), SUNDAY, {"chicken_breast": 600})
    chicken = next(g for g in pricier.groceries if g.key == "bls:chicken_breast")
    assert chicken.package.price_cents == 600
    assert pricier.result.total_cents > seed.result.total_cents


async def test_only_kitchen_items_the_user_gave_are_free():
    # Claude adds an item the user never listed; it must not be credited.
    analysis = RequestAnalysis(
        restricted_terms=[],
        dish_count=None,
        staples_on_hand=True,
        taste_notes="",
        inventory=[
            InventoryWeight(name="Eggs", grams=300),
            InventoryWeight(name="Chicken breast", grams=2000),
        ],
    )

    def from_kitchen(brief):
        recipes = bowls_for(brief)
        for r in recipes:
            r.ingredients[0].inventory_name = "chicken breast"
        return recipes

    drafter = FakeDrafter([from_kitchen], analysis=analysis)
    best, _ = await generator(drafter).generate(
        request(restricted_ingredients=[], inventory=[{"name": "eggs", "quantity": 6}]), SUNDAY
    )
    assert drafter.briefs[0].inventory == ["Eggs"]
    chicken = next(g for g in best.groceries if g.key == "bls:chicken_breast")
    assert chicken.on_hand_grams == 0


async def test_staples_must_be_bought_when_preferences_say_so():
    analysis = RequestAnalysis(
        restricted_terms=[], dish_count=None, staples_on_hand=False, taste_notes="", inventory=[]
    )
    drafter = FakeDrafter(analysis=analysis)
    best, _ = await generator(drafter).generate(request(restricted_ingredients=[]), SUNDAY)
    assert drafter.briefs[0].staples_on_hand is False
    oil = next(g for g in best.groceries if g.key == "name:olive oil")
    assert not oil.staple


async def test_solver_grams_match_the_saved_recipe():
    def fractional(brief):
        recipes = bowls_for(brief)
        for r in recipes:
            r.ingredients[2].grams_per_serving = 0.4  # rounds to 0, so it's floored at 1 g
        return recipes

    best, _ = await generator(FakeDrafter([fractional])).generate(request(), SUNDAY)
    from app.services.plan_generation import serving_grams

    broccoli = best.recipes[0].ingredients[2]
    assert serving_grams(broccoli) == 1


async def test_saved_batches_add_up_to_what_the_solver_covered():
    from app.models.meal_plan import MealPlan
    from app.services.plan_generation import fill_plan

    best, notes = await generator().generate(request(), SUNDAY)
    plan = MealPlan()
    fill_plan(plan, best, notes)
    for r, recipe in enumerate(plan.recipes):
        for ing, draft in zip(recipe.ingredients, best.recipes[r].ingredients, strict=True):
            assert ing["grams"] == ing["grams_per_serving"] * best.result.servings[r]


async def test_saved_recipes_carry_an_everyday_unit():
    from app.models.meal_plan import MealPlan
    from app.services.plan_generation import fill_plan

    best, notes = await generator().generate(request(), SUNDAY)
    plan = MealPlan()
    fill_plan(plan, best, notes)
    by_name = {i["name"]: i for i in plan.recipes[0].ingredients}
    assert (by_name["white rice"]["unit"], by_name["white rice"]["grams_per_unit"]) == ("cup", 185)
    assert (by_name["olive oil"]["unit"], by_name["olive oil"]["grams_per_unit"]) == ("tbsp", 14)
    # A fixed-weight unit uses its real weight.
    assert by_name["chicken breast"]["grams_per_unit"] == 453.6
    # No unit from Claude (an older draft): grams.
    assert (by_name["broccoli"]["unit"], by_name["broccoli"]["grams_per_unit"]) == ("g", 1.0)
    # Assumed staples are listed in the recipe's unit. Quantity stays in grams for older apps.
    oil = next(g for g in plan.grocery_items if g.name == "Olive oil")
    assert oil.in_kitchen and (oil.unit, oil.display_unit) == ("g", "tbsp")
    assert oil.display_grams_per_unit == 14


def kitchen_plan_items(inventory, analysis_inventory, uses):
    """In-kitchen grocery items for a plan whose bowls use the given kitchen items."""
    from app.models.meal_plan import MealPlan
    from app.services.plan_generation import fill_plan

    analysis = RequestAnalysis(
        restricted_terms=[],
        dish_count=None,
        staples_on_hand=True,
        taste_notes="",
        inventory=analysis_inventory,
    )

    def from_kitchen(brief):
        recipes = bowls_for(brief)
        for n, r in enumerate(recipes):
            for index, names in uses.items():
                # A list alternates between recipes, so several kitchen items share a line.
                r.ingredients[index].inventory_name = (
                    names[n % len(names)] if isinstance(names, list) else names
                )
        return recipes

    async def run():
        best, notes = await generator(FakeDrafter([from_kitchen], analysis=analysis)).generate(
            request(restricted_ingredients=[], inventory=inventory), SUNDAY
        )
        plan = MealPlan()
        fill_plan(plan, best, notes)
        return best, {g.name: g for g in plan.grocery_items if g.in_kitchen}

    return run()


async def test_kitchen_items_are_listed_in_the_users_unit():
    best, kitchen = await kitchen_plan_items(
        [
            {"name": "chicken breast", "quantity": 5, "unit": "lb"},
            {"name": "white rice", "quantity": 1, "unit": "bag"},
        ],
        [
            InventoryWeight(name="Chicken breast", grams=2268),
            InventoryWeight(name="White rice", grams=10_000),
        ],
        {0: "chicken breast", 1: "white rice"},
    )
    chicken, rice = kitchen["Chicken breast"], kitchen["White rice"]
    used = sum(150 * m.portion for m in best.result.meals)
    assert (chicken.unit, chicken.quantity) == ("g", round(min(used, 2268)))
    # 5 lb is 2268 g by the user's count, so a "lb" here is 2268 / 5 g.
    assert chicken.display_unit == "lb"
    assert chicken.display_grams_per_unit == pytest.approx(2268 / 5)
    # The week's rice is well under a quarter of a 10 kg bag: shown in cups, not "¼ bag".
    assert rice.quantity < 2500
    assert (rice.display_unit, rice.display_grams_per_unit) == ("cup", 185)


async def test_two_kitchen_items_on_one_line_use_the_recipe_unit():
    _, kitchen = await kitchen_plan_items(
        [
            {"name": "chicken breast", "quantity": 2, "unit": "pack"},
            {"name": "frozen chicken", "quantity": 1, "unit": "bag"},
        ],
        [
            InventoryWeight(name="Chicken breast", grams=2268),
            InventoryWeight(name="Frozen chicken", grams=1360),
        ],
        {0: ["chicken breast", "frozen chicken"]},
    )
    # Both items count toward one line, and 2 packs plus 1 bag have no single unit.
    chicken = kitchen["Chicken breast"]
    assert chicken.quantity > 0
    assert (chicken.display_unit, chicken.display_grams_per_unit) == ("lb", 453.6)


def test_unusable_units_fall_back_to_grams():
    from app.services.plan_generation import display_unit

    assert display_unit("egg", 50) == ("egg", 50)
    assert display_unit("  ", 50) == ("g", 1.0)
    assert display_unit("cup", 0) == ("g", 1.0)
    # Fixed weights ignore Claude's number.
    assert display_unit("g", 100) == ("g", 1.0)
    assert display_unit("lb", 1) == ("lb", 453.6)


def test_old_drafts_without_units_still_load():
    from app.services.recipe_ai import DraftIngredient

    old = ingredient("eggs", 100).model_dump(mode="json")
    del old["unit"], old["grams_per_unit"]
    assert DraftIngredient.model_validate(old).unit == "g"


def test_kitchen_weights_the_user_gave_are_exact():
    from app.schemas.plan import InventoryItem
    from app.services.plan_generation import kitchen_inventory

    items = kitchen_inventory(
        [
            InventoryItem(name="chicken breast", quantity=5, unit="lb"),
            InventoryItem(name="milk", quantity=1, unit="gal"),
            InventoryItem(name="eggs", quantity=6),
            InventoryItem(name="rice", quantity=1, unit="bag"),
            InventoryItem(name="tofu"),
        ],
        [
            # Claude's guesses, one of them off, and one item it skipped.
            InventoryWeight(name="Chicken breast", grams=1500),
            InventoryWeight(name="Eggs", grams=300),
            InventoryWeight(name="Rice", grams=2000),
            InventoryWeight(name="Butter", grams=250),
        ],
    )
    grams = {i.name: i.grams for i in items}
    # lb and gal are converted exactly, counts and bags keep Claude's estimate, and items
    # with neither (tofu, with no amount and no estimate) or that the user never gave
    # (butter) are left out.
    assert grams == {"Chicken breast": 2268, "milk": 3785, "Eggs": 300, "Rice": 2000}
    assert next(i for i in items if i.name == "Eggs").quantity == 6


async def test_usda_measures_replace_claudes_estimates():
    from app.models.meal_plan import MealPlan
    from app.services.measures import Portion
    from app.services.plan_generation import fill_plan

    nutrition = FakeNutrition(
        {"white rice": Nutrients(360, 7)}, portions={"white rice": (Portion("cup", "cup", 190.0),)}
    )
    best, notes = await generator(nutrition=nutrition).generate(request(), SUNDAY)
    plan = MealPlan()
    fill_plan(plan, best, notes)
    by_name = {i["name"]: i for i in plan.recipes[0].ingredients}
    # USDA's cup of rice; oil has no USDA measure here, so Claude's tbsp stays.
    assert by_name["white rice"]["grams_per_unit"] == 190.0
    assert by_name["olive oil"]["grams_per_unit"] == 14
    # The saved draft keeps USDA's value for swaps and re-plans.
    assert plan.recipes[0].draft["ingredients"][1]["grams_per_unit"] == 190.0


async def test_usda_measures_of_a_wrong_match_are_ignored():
    from app.models.meal_plan import MealPlan
    from app.services.measures import Portion
    from app.services.plan_generation import fill_plan

    # "White rice" matched to something with far more protein: not rice, so not its cup.
    nutrition = FakeNutrition(
        {"white rice": Nutrients(360, 40)}, portions={"white rice": (Portion("cup", "cup", 120.0),)}
    )
    best, notes = await generator(nutrition=nutrition).generate(request(), SUNDAY)
    plan = MealPlan()
    fill_plan(plan, best, notes)
    rice = next(i for i in plan.recipes[0].ingredients if i["name"] == "white rice")
    assert rice["grams_per_unit"] == 185
