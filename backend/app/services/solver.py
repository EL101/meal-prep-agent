"""The portion solver: which dish each meal gets, how much of it, and what to buy.

Built on OR-Tools CP-SAT. The budget is a hard constraint, never traded off: the grocery total
(whole packages, kitchen items free) must be at or under the cap, or there is no solution.
Calories and protein are soft: no penalty while the week averages within ±10% of the goals
and each day within ±20%, and a penalty that grows with the distance outside those bands.
"""

from dataclasses import dataclass, field
from datetime import date

from ortools.sat.python import cp_model

# Portions are in quarter servings, from 0.5 to 2 servings.
QUARTER = 4
MIN_PORTION_Q = 2
MAX_PORTION_Q = 8

WEEK_BAND = 0.10
DAY_BAND = 0.20
# A week off target is worse than one day off target.
WEEK_WEIGHT = 3
# Each extra serving of the same dish on one day, when the window has other dishes.
REPEAT_PENALTY = 50
PORTION_KCAL = 15
SOLVE_SECONDS = 15.0


@dataclass(frozen=True)
class SolverRecipe:
    window: int
    kcal_per_serving: int
    protein_g_per_serving: int
    # Grocery item key -> grams in one serving.
    grams_per_serving: dict[str, int]


@dataclass(frozen=True)
class SolverItem:
    key: str
    package_grams: int
    # 0 for items assumed on hand (salt, oil).
    package_price_cents: int
    # Already in the kitchen, used before buying any.
    on_hand_grams: int = 0


@dataclass(frozen=True)
class Slot:
    day: date
    meal_number: int
    window: int


@dataclass(frozen=True)
class SolverInput:
    recipes: list[SolverRecipe]
    items: list[SolverItem]
    slots: list[Slot]
    daily_kcal: int
    daily_protein_g: int
    budget_cap_cents: int
    # Slot index -> recipe index, for locked meals that must keep their dish.
    pinned: dict[int, int] = field(default_factory=dict)
    # Slot index -> servings, for pinned meals whose portion must stay as it is (quarter steps).
    fixed_portions: dict[int, float] = field(default_factory=dict)


@dataclass(frozen=True)
class MealChoice:
    slot: Slot
    recipe: int
    portion: float


@dataclass(frozen=True)
class SolverResult:
    meals: list[MealChoice]
    # Grocery item key -> whole packages to buy.
    packages: dict[str, int]
    total_cents: int
    # Recipe index -> servings cooked.
    servings: dict[int, float]
    daily_kcal: dict[date, float]
    daily_protein_g: dict[date, float]

    @property
    def avg_kcal(self) -> float:
        return sum(self.daily_kcal.values()) / len(self.daily_kcal)

    @property
    def avg_protein_g(self) -> float:
        return sum(self.daily_protein_g.values()) / len(self.daily_protein_g)


def _band_penalty(
    model: cp_model.CpModel, value: cp_model.LinearExpr, target: int, band: float, ub: int
) -> cp_model.IntVar:
    """A variable equal to how far `value` lies outside target ± band (0 inside it)."""
    over = model.new_int_var(0, ub, "over")
    under = model.new_int_var(0, ub, "under")
    model.add(over >= value - int(target * (1 + band)))
    model.add(under >= int(target * (1 - band)) - value)
    dist = model.new_int_var(0, ub, "dist")
    model.add(dist == over + under)
    return dist


def solve(data: SolverInput) -> SolverResult | None:
    """The best week under the budget cap, or None if no week fits under it."""
    model = cp_model.CpModel()
    days = sorted({s.day for s in data.slots})
    by_window: dict[int, list[int]] = {}
    for r, recipe in enumerate(data.recipes):
        by_window.setdefault(recipe.window, []).append(r)

    # choose[s, r]: slot s eats recipe r. portion[s, r]: quarter servings, 0 when not chosen.
    choose: dict[tuple[int, int], cp_model.IntVar] = {}
    portion: dict[tuple[int, int], cp_model.IntVar] = {}
    for s, slot in enumerate(data.slots):
        options = by_window.get(slot.window, [])
        if not options:
            return None
        for r in options:
            choose[s, r] = model.new_bool_var(f"choose_{s}_{r}")
            portion[s, r] = model.new_int_var(0, MAX_PORTION_Q, f"portion_{s}_{r}")
            model.add(portion[s, r] >= MIN_PORTION_Q).only_enforce_if(choose[s, r])
            model.add(portion[s, r] == 0).only_enforce_if(~choose[s, r])
        model.add_exactly_one(choose[s, r] for r in options)
        pin = data.pinned.get(s)
        if pin is not None:
            if (s, pin) not in choose:
                return None
            model.add(choose[s, pin] == 1)
            fixed = data.fixed_portions.get(s)
            if fixed is not None:
                model.add(portion[s, pin] == round(fixed * QUARTER))

    # Every dish cooked is eaten at least once.
    servings_q: dict[int, cp_model.LinearExpr] = {}
    for r in range(len(data.recipes)):
        keys = [k for k in choose if k[1] == r]
        if not keys:
            return None
        model.add(sum(choose[k] for k in keys) >= 1)
        servings_q[r] = sum(portion[k] for k in keys)

    # Whole packages cover what the recipes use, after what's already in the kitchen.
    packages: dict[str, cp_model.IntVar] = {}
    max_servings_q = MAX_PORTION_Q * len(data.slots)
    for item in data.items:
        need_q = sum(
            recipe.grams_per_serving.get(item.key, 0) * servings_q[r]
            for r, recipe in enumerate(data.recipes)
            if recipe.grams_per_serving.get(item.key)
        )
        max_need = max_servings_q * max(
            (rec.grams_per_serving.get(item.key, 0) for rec in data.recipes), default=0
        )
        packages[item.key] = model.new_int_var(
            0, max_need // (QUARTER * item.package_grams) + 1, f"packages_{item.key}"
        )
        model.add(
            QUARTER * item.package_grams * packages[item.key] + QUARTER * item.on_hand_grams
            >= need_q
        )
    total = sum(item.package_price_cents * packages[item.key] for item in data.items)
    model.add(total <= data.budget_cap_cents)

    # Soft goals, in quarter units so every coefficient is an integer.
    kcal_ub = MAX_PORTION_Q * 10_000 * len(data.slots)
    penalties: list[cp_model.LinearExpr] = []
    day_kcal = {}
    day_protein = {}
    for day in days:
        day_slots = [s for s, slot in enumerate(data.slots) if slot.day == day]
        day_kcal[day] = sum(
            data.recipes[r].kcal_per_serving * portion[s, r]
            for s in day_slots
            for r in by_window[data.slots[s].window]
        )
        day_protein[day] = sum(
            data.recipes[r].protein_g_per_serving * portion[s, r]
            for s in day_slots
            for r in by_window[data.slots[s].window]
        )
        # Variety: the same dish twice in one day only when the window has nothing else.
        window_recipes = by_window[data.slots[day_slots[0]].window]
        if len(window_recipes) > 1:
            for r in window_recipes:
                repeats = model.new_int_var(0, len(day_slots), f"repeat_{day}_{r}")
                model.add(repeats >= sum(choose[s, r] for s in day_slots) - 1)
                penalties.append(REPEAT_PENALTY * repeats)

    # Weigh calories and protein by their goals, so a 10% miss costs the same for each.
    centering: list[cp_model.LinearExpr] = []
    goals = [(day_kcal, QUARTER * data.daily_kcal, max(1, data.daily_protein_g))]
    if data.daily_protein_g > 0:
        goals.append((day_protein, QUARTER * data.daily_protein_g, data.daily_kcal))
    for per_day, target, weight in goals:
        week_dist = _band_penalty(
            model, sum(per_day.values()), target * len(days), WEEK_BAND, kcal_ub
        )
        penalties.append(WEEK_WEIGHT * weight * week_dist)
        for value in per_day.values():
            penalties.append(weight * _band_penalty(model, value, target, DAY_BAND, kcal_ub))
        # Inside the band, a light pull toward the goal itself, so plans don't all sit at
        # the cheap edge of it.
        centering.append(
            weight * _band_penalty(model, sum(per_day.values()), target * len(days), 0, kcal_ub)
        )

    # Portions near one serving: a quarter serving away from 1 costs as much as being
    # PORTION_KCAL kcal further from the weekly calorie goal.
    for (s, r), p in portion.items():
        dev = model.new_int_var(0, MAX_PORTION_Q, f"dev_{s}_{r}")
        model.add(dev >= p - QUARTER * choose[s, r])
        model.add(dev >= QUARTER * choose[s, r] - p)
        centering.append(PORTION_KCAL * QUARTER * max(1, data.daily_protein_g) * dev)

    # Band misses dominate, then closeness to the goals, then spending less.
    model.minimize(sum(penalties) * 100 + sum(centering) + total)

    solver = cp_model.CpSolver()
    solver.parameters.max_time_in_seconds = SOLVE_SECONDS
    solver.parameters.num_workers = 8
    status = solver.solve(model)
    if status not in (cp_model.OPTIMAL, cp_model.FEASIBLE):
        return None

    meals = [
        MealChoice(slot, r, solver.value(portion[s, r]) / QUARTER)
        for s, slot in enumerate(data.slots)
        for r in by_window[slot.window]
        if solver.boolean_value(choose[s, r])
    ]
    return SolverResult(
        meals=meals,
        packages={k: solver.value(v) for k, v in packages.items()},
        total_cents=sum(
            item.package_price_cents * solver.value(packages[item.key]) for item in data.items
        ),
        servings={r: solver.value(servings_q[r]) / QUARTER for r in servings_q},
        daily_kcal={d: solver.value(day_kcal[d]) / QUARTER for d in days},
        daily_protein_g={d: solver.value(day_protein[d]) / QUARTER for d in days},
    )
