"""Placeholder plan builder, so the app can be built against real endpoints.

It follows the week's shape (cook days, dishes per session, meals per day) but makes up the
dishes and prices. Claude, nutrition data, real prices and the solver replace it later.
"""

from dataclasses import dataclass
from datetime import date
from itertools import cycle

from app.models.grocery_item import GroceryCategory, GroceryItem, PriceSource
from app.models.planned_meal import PlannedMeal
from app.models.recipe import Recipe
from app.schemas.plan import PlanRequest
from app.services.planning_rules import cook_windows, unique_dish_counts

# Spend 90% of the budget, under the 95% target real plans aim for.
STUB_SPEND_SHARE = 0.9


@dataclass
class StubPlan:
    recipes: list[Recipe]
    meals: list[PlannedMeal]
    grocery_items: list[GroceryItem]
    est_total_cents: int


def build_stub_plan(request: PlanRequest, week_start: date) -> StubPlan:
    windows = cook_windows(week_start, request.cook_days)
    counts = unique_dish_counts(windows, request.session_minutes, request.meals_per_day)
    kcal = round(request.daily_kcal / request.meals_per_day)
    protein = round(request.daily_protein_g / request.meals_per_day)

    recipes: list[Recipe] = []
    meals: list[PlannedMeal] = []
    for window, count in zip(windows, counts, strict=True):
        dishes = [
            Recipe(
                position=len(recipes) + i,
                name=f"Sample dish {len(recipes) + i + 1}",
                cook_day=window.cook_day,
                batch_servings=0.0,
                kcal_per_serving=kcal,
                protein_g_per_serving=protein,
                active_minutes=request.session_minutes // count,
                needs_freezing=window.needs_freezing,
                ingredients=[],
                steps=[],
            )
            for i in range(count)
        ]
        slots = [(day, n) for day in window.days for n in range(1, request.meals_per_day + 1)]
        for (day, meal_number), dish in zip(slots, cycle(dishes)):
            dish.batch_servings += 1.0
            meals.append(PlannedMeal(date=day, meal_number=meal_number, recipe=dish, portion=1.0))
        recipes.extend(dishes)

    spend = int(request.budget_cents * STUB_SPEND_SHARE)
    share, extra = divmod(spend, len(recipes))
    categories = cycle(GroceryCategory)
    grocery_items = [
        GroceryItem(
            name=f"Ingredients for {recipe.name}",
            category=next(categories),
            quantity=1.0,
            unit="set",
            price_cents=share + (1 if i < extra else 0),
            price_source=PriceSource.STUB,
            in_kitchen=False,
        )
        for i, recipe in enumerate(recipes)
    ]
    grocery_items += [
        GroceryItem(
            name=item.name,
            category=GroceryCategory.PANTRY_AND_FROZEN,
            quantity=item.quantity or 1.0,
            unit=item.unit or "item",
            price_cents=0,
            price_source=PriceSource.STUB,
            in_kitchen=True,
        )
        for item in request.inventory
    ]
    return StubPlan(recipes, meals, grocery_items, sum(g.price_cents for g in grocery_items))
