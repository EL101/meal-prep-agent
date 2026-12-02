from datetime import date, timedelta

from app.services.solver import Slot, SolverInput, SolverItem, SolverRecipe, solve

SUNDAY = date(2026, 11, 29)
DAYS = [SUNDAY + timedelta(days=i) for i in range(7)]


def slots(meals_per_day: int = 3, split: int | None = 3) -> list[Slot]:
    """Two windows by default: Sunday covers 3 days, Wednesday 4."""
    return [
        Slot(day, n, 0 if split is None or i < split else 1)
        for i, day in enumerate(DAYS)
        for n in range(1, meals_per_day + 1)
    ]


# ~700 kcal and 50 g protein a serving.
CHICKEN = SolverRecipe(0, 700, 50, {"chicken": 150, "rice": 100})
BEANS = SolverRecipe(1, 700, 30, {"beans": 120, "rice": 100})
ITEMS = [
    SolverItem("chicken", package_grams=454, package_price_cents=420),
    SolverItem("rice", package_grams=908, package_price_cents=210),
    SolverItem("beans", package_grams=454, package_price_cents=165),
]


def data(**overrides) -> SolverInput:
    fields = {
        "recipes": [CHICKEN, BEANS],
        "items": ITEMS,
        "slots": slots(),
        "daily_kcal": 2100,
        "daily_protein_g": 120,
        "budget_cap_cents": 6000,
    }
    return SolverInput(**(fields | overrides))


def test_meets_goals_when_the_budget_allows():
    result = solve(data())
    assert result is not None
    assert abs(result.avg_kcal - 2100) <= 210
    assert abs(result.avg_protein_g - 120) <= 12
    for day in DAYS:
        assert abs(result.daily_kcal[day] - 2100) <= 2100 * 0.2


def test_every_slot_gets_one_dish_from_its_window_within_portion_limits():
    result = solve(data())
    assert len(result.meals) == 21
    assert {(m.slot.day, m.slot.meal_number) for m in result.meals} == {
        (s.day, s.meal_number) for s in slots()
    }
    for meal in result.meals:
        assert meal.slot.window == [CHICKEN, BEANS][meal.recipe].window
        assert 0.5 <= meal.portion <= 2
        assert (meal.portion * 4) == int(meal.portion * 4)  # quarter servings


def test_budget_is_a_hard_ceiling_counting_whole_packages():
    result = solve(data())
    grams = {"chicken": 0.0, "rice": 0.0, "beans": 0.0}
    for meal in result.meals:
        for key, g in [CHICKEN, BEANS][meal.recipe].grams_per_serving.items():
            grams[key] += g * meal.portion
    prices = {i.key: i for i in ITEMS}
    for key, need in grams.items():
        assert result.packages[key] * prices[key].package_grams >= need
    assert result.total_cents == sum(
        result.packages[k] * prices[k].package_price_cents for k in grams
    )
    assert result.total_cents <= 6000


def test_tight_budget_gives_up_goals_not_the_budget():
    roomy = solve(data())
    tight = solve(data(budget_cap_cents=2000))
    assert tight is not None
    assert tight.total_cents <= 2000
    assert tight.avg_kcal < roomy.avg_kcal


def test_no_solution_when_even_half_portions_cost_too_much():
    assert solve(data(budget_cap_cents=500)) is None


def test_kitchen_items_are_used_first_and_free():
    full = solve(data())
    stocked = [
        SolverItem("chicken", 454, 420, on_hand_grams=5000),
        *ITEMS[1:],
    ]
    with_kitchen = solve(data(items=stocked))
    assert with_kitchen.packages["chicken"] == 0
    assert with_kitchen.total_cents < full.total_cents


def test_every_dish_is_eaten_and_dishes_vary_within_a_day():
    two_dishes = [CHICKEN, SolverRecipe(0, 700, 50, {"chicken": 150, "rice": 100})]
    result = solve(data(recipes=two_dishes, slots=slots(split=None)))
    assert {m.recipe for m in result.meals} == {0, 1}
    for day in DAYS:
        eaten = [m.recipe for m in result.meals if m.slot.day == day]
        assert set(eaten) == {0, 1}


def test_no_protein_goal():
    result = solve(data(daily_protein_g=0))
    assert result is not None and abs(result.avg_kcal - 2100) <= 210


def test_pinned_slots_keep_their_dish():
    # Two dishes in one window; pin the first three meals to the second dish.
    eggs = SolverRecipe(0, 500, 35, {"chicken": 60, "rice": 50})
    pins = {0: 1, 1: 1, 2: 1}
    result = solve(data(recipes=[CHICKEN, eggs], slots=slots(split=None), pinned=pins))
    assert result is not None
    by_slot = {(m.slot.day, m.slot.meal_number): m.recipe for m in result.meals}
    for s in pins:
        slot = slots(split=None)[s]
        assert by_slot[(slot.day, slot.meal_number)] == 1


def test_a_pin_outside_the_slots_window_has_no_solution():
    assert solve(data(pinned={0: 1})) is None


def test_fixed_portions_keep_a_pinned_meal_as_it_is():
    first = slots()[0]
    result = solve(data(pinned={0: 0}, fixed_portions={0: 1.75}))
    assert result is not None
    meal = next(m for m in result.meals if m.slot == first)
    assert meal.recipe == 0 and meal.portion == 1.75
