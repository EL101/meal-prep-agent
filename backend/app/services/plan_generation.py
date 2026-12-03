"""The plan generation job: turn a pending plan into a ready (or failed) one.

1. Claude reads the request: expands never-include tags, finds a dish count in the
   preferences, and weighs the kitchen items.
2. Claude drafts recipes for each cook session.
3. Code checks every recipe (never-include, equipment, freezing, hands-on time).
4. Nutrition (USDA, else Claude's estimate) and prices: the user's receipt (this plan's scans,
   then receipts from the same store in the last 60 days), else the Kroger shelf price at a
   Kroger store, else BLS or Claude's estimate, scaled by the store's factor when the user's
   receipts show how that store compares with average prices.
5. The solver sets portions and packages under the budget cap.
6. A plan that doesn't fit goes back to Claude, up to `plan_max_retries` times. After that
   the best plan under budget is saved with a note on the missed goal. A plan is never saved
   over budget, and a never-include hit in the final plan fails the job.

A re-plan keeps the dishes of its locked meals: they go into every draft as they are, Claude
writes only the rest, and the solver keeps each locked meal on its dish.
"""

import asyncio
import logging
import math
import time
import uuid
from collections.abc import Awaitable, Callable, Mapping, Sequence
from dataclasses import dataclass, field, replace
from datetime import date

from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker

from app.config import Settings
from app.models.grocery_item import GroceryItem, PriceSource
from app.models.meal_plan import MealPlan, PlanStatus
from app.models.planned_meal import PlannedMeal
from app.models.recipe import Recipe
from app.repositories.grocery_price import GroceryPriceRepository
from app.repositories.inventory_scan import InventoryScanRepository
from app.repositories.meal_plan import MealPlanRepository
from app.schemas.plan import InventoryItem, PlanRequest
from app.services.kroger import KrogerClient, KrogerError, size_grams
from app.services.measures import usda_grams_per_unit
from app.services.nutrition import Nutrients, NutritionLookup, NutritionSource, agrees, nutrient_key
from app.services.planning_rules import (
    FRIDGE_DAYS,
    CookWindow,
    apply_dish_count,
    cook_windows,
    unique_dish_counts,
)
from app.services.pricing import (
    Package,
    ReceiptPrice,
    bls_catalog,
    bls_items,
    name_key,
    package_for,
    receipt_prices,
    scaled,
    store_factor,
)
from app.services.receipt_memory import (
    as_price,
    as_prices,
    confirmed_scan_items,
    remembered_prices,
    save_confirmed_prices,
)
from app.services.recipe_ai import (
    CookSessionBrief,
    DraftIngredient,
    DraftRecipe,
    InventoryWeight,
    PlanGenerationError,
    RecipeBrief,
    RecipeDrafter,
    RequestAnalysis,
)
from app.services.recipe_checks import (
    fit_session_time,
    is_staple,
    recipe_problems,
    restricted_hits,
    words,
)
from app.services.solver import Slot, SolverInput, SolverItem, SolverRecipe, SolverResult, solve

logger = logging.getLogger(__name__)

GOAL_BAND = 0.10
# A budget cap no week reaches, for swaps the user chose over budget.
UNCAPPED_CENTS = 10**9
# Kroger product searches at once, per plan.
KROGER_CONCURRENCY = 5


@dataclass
class GroceryLine:
    key: str
    name: str
    package: Package
    on_hand_grams: int = 0
    staple: bool = False
    # How the first recipe using it measures it, for amounts shown in everyday units.
    unit: str = "g"
    grams_per_unit: float = 1.0
    # The kitchen item's amount as the user confirmed it on A2 ("6", "5 lb"). Only kept when
    # one kitchen item covers the line: two items' units can't be added up.
    on_hand_quantity: float | None = None
    on_hand_unit: str | None = None
    kitchen_items: int = 0


@dataclass(frozen=True)
class LockedMeal:
    """A meal locked on the plan being re-planned. Meals that share a dish share `recipe`."""

    day: date
    meal_number: int
    recipe: DraftRecipe


@dataclass(frozen=True)
class FixedMeal:
    """A meal whose dish is already chosen, for `PlanGenerator.reprice`.

    `recipe` indexes the recipes passed with it. A locked meal also keeps its `portion`;
    None lets the solver set it.
    """

    day: date
    meal_number: int
    recipe: int
    portion: float | None = None


@dataclass
class Candidate:
    """One solved draft."""

    recipes: list[DraftRecipe]
    windows: list[int]
    kcal: list[int]
    protein: list[int]
    groceries: list[GroceryLine]
    result: SolverResult
    within_margin: bool
    goal_miss: float
    missing_dishes: int
    # (day, meal number) of the meals kept from a locked meal.
    locked_slots: frozenset[tuple[date, int]] = frozenset()

    @property
    def rank(self) -> tuple:
        return (not self.within_margin, self.missing_dishes > 0, self.goal_miss)


@dataclass
class Attempt:
    candidate: Candidate | None = None
    feedback: list[str] = field(default_factory=list)
    # Fit within the margin and within ±10% of both goals, with every dish asked for.
    fits: bool = False


def dollars(cents: int) -> str:
    return f"${cents / 100:,.2f}".replace(".00", "")


def _goal_miss(avg: float, goal: int) -> float:
    """How far outside goal ± 10% the average is, as a share of the goal."""
    if goal <= 0:
        return 0.0
    return max(0.0, abs(avg - goal) / goal - GOAL_BAND)


class PlanGenerator:
    def __init__(
        self,
        drafter: RecipeDrafter,
        nutrition: NutritionSource,
        settings: Settings,
        solver: Callable[[SolverInput], SolverResult | None] = solve,
        refresh_prices: Callable[[AsyncSession], Awaitable[None]] | None = None,
        kroger: KrogerClient | None = None,
    ) -> None:
        self.drafter = drafter
        self.nutrition = nutrition
        self.settings = settings
        # One USDA matching budget for the whole plan, so retries can't each spend it.
        self.match_seconds_left = float(settings.usda_match_seconds)
        # The fast model's tokens for USDA matching, separate from the drafter's.
        self.nutrition_input_tokens = 0
        self.nutrition_output_tokens = 0
        self.solve = solver
        self.latest_prices: dict[str, int] = {}
        # Called with the job's session before prices are read (see price_refresh).
        self.refresh_prices = refresh_prices
        # Shelf prices for plans at a Kroger store; None when Kroger isn't set up.
        self.kroger = kroger
        self.receipt_prices: Mapping[str, ReceiptPrice] = {}
        self.kroger_location_id: str | None = None
        # The store's prices relative to BLS averages, from the user's receipts; None if unknown.
        self.price_factor: float | None = None
        # What Claude read from the request, never-include terms expanded; set by `generate`.
        self.analysis: RequestAnalysis | None = None

    async def generate(
        self,
        request: PlanRequest,
        week_start,
        latest_prices: dict[str, int] | None = None,
        locked: Sequence[LockedMeal] = (),
        receipts: Mapping[str, ReceiptPrice] | None = None,
        price_factor: float | None = None,
    ) -> tuple[Candidate, list[str]]:
        self.latest_prices = latest_prices or {}
        self.receipt_prices = receipts or {}
        self.price_factor = price_factor
        self.kroger_location_id = request.store.kroger_location_id
        windows = cook_windows(week_start, request.cook_days)
        counts = unique_dish_counts(windows, request.session_minutes, request.meals_per_day)
        kept, locked = _kept_dishes(windows, locked)

        analysis = await self.drafter.analyze(
            request.restricted_ingredients,
            request.preferences,
            [i.model_dump(exclude_none=True) for i in request.inventory],
        )
        terms = list(
            dict.fromkeys(
                [*request.restricted_ingredients]
                + [" ".join(t.lower().split()) for t in analysis.restricted_terms if t.strip()]
            )
        )
        if analysis.dish_count:
            counts = apply_dish_count(windows, counts, analysis.dish_count, request.meals_per_day)
        # Kept dishes count toward their window's dishes; Claude writes the rest.
        counts = [max(c, len(k)) for c, k in zip(counts, kept, strict=True)]
        analysis = analysis.model_copy(
            update={
                "inventory": kitchen_inventory(request.inventory, analysis.inventory),
                "restricted_terms": terms,
            }
        )
        self.analysis = analysis

        brief = RecipeBrief(
            sessions=[
                CookSessionBrief(
                    w.cook_day,
                    w.days,
                    c - len(k),
                    len(w.days) * request.meals_per_day,
                    w.needs_freezing,
                )
                for w, c, k in zip(windows, counts, kept, strict=True)
                if c > len(k)
            ],
            session_minutes=request.session_minutes,
            equipment=request.equipment,
            restricted_terms=terms,
            taste_notes=analysis.taste_notes,
            budget_cents=request.budget_cents,
            daily_kcal=request.daily_kcal,
            daily_protein_g=request.daily_protein_g,
            meals_per_day=request.meals_per_day,
            inventory=[i.name for i in analysis.inventory],
            bls_catalog=bls_catalog(),
            staples_on_hand=analysis.staples_on_hand,
            kept_dishes=[r.name for k in kept for r in k],
        )

        best: Candidate | None = None
        problems: list[str] = []
        for attempt_no in range(1 + max(0, self.settings.plan_max_retries)):
            # Every dish already kept from locked meals: nothing for Claude to write.
            drafts = await self.drafter.draft(brief) if brief.sessions else []
            attempt = await self._try(
                drafts, request, windows, counts, terms, analysis, kept, locked
            )
            logger.info(
                "plan draft %d: fits=%s feedback=%s", attempt_no + 1, attempt.fits, attempt.feedback
            )
            if attempt.candidate and (best is None or attempt.candidate.rank < best.rank):
                best = attempt.candidate
            if attempt.fits:
                break
            problems = attempt.feedback
            brief = replace(brief, feedback=[*brief.feedback, *attempt.feedback])

        if best is None:
            raise PlanGenerationError(
                f"Couldn't fit a week of meals under {dollars(request.budget_cents)} with these "
                "settings. Try a higher budget, more cook time or fewer restrictions."
                if not problems or any("budget" in p for p in problems)
                else "Couldn't write recipes that fit your settings. Try again, or loosen "
                "the equipment, time or never-include choices."
            )

        # The final check runs again on what will be saved, whatever happened above.
        for recipe in best.recipes:
            hits = restricted_hits(recipe, terms)
            if hits:
                logger.error("never-include hit in final plan: %s %s", recipe.name, hits)
                raise PlanGenerationError("A recipe broke your never-include list, so no plan.")
        if best.result.total_cents > request.budget_cents:
            raise PlanGenerationError("The plan went over budget, so no plan.")

        return best, self.plan_notes(best, request)

    def plan_notes(self, best: Candidate, request: PlanRequest) -> list[str]:
        notes = self._notes(best, request)
        if self.price_factor is not None:
            change = round(abs(self.price_factor - 1) * 100)
            notes.append(
                f"Average prices are {change}% {'higher' if self.price_factor > 1 else 'lower'} "
                f"here, to match your receipts from {request.store.name}."
            )
        return notes

    async def reprice(
        self,
        request: PlanRequest,
        windows: list[CookWindow],
        recipes: list[DraftRecipe],
        kcal: list[int],
        protein: list[int],
        analysis: RequestAnalysis,
        meals: Sequence[FixedMeal],
        latest_prices: dict[str, int] | None = None,
        receipts: Mapping[str, ReceiptPrice] | None = None,
        price_factor: float | None = None,
    ) -> Candidate | None:
        """Re-price and re-portion a week whose dishes are all chosen, with no Claude call.

        Each meal keeps the dish it's given; a locked meal keeps its portion too. The solver
        sets every other portion and the packages to buy, under the budget's safety margin
        when it can, else under the budget, else as cheaply as it can over it: the dishes are
        the user's choice, so a swap may go over budget (the plan's notes say so). None only
        when the solver finds no week at all.
        """
        self.latest_prices = latest_prices or {}
        self.receipt_prices = receipts or {}
        self.price_factor = price_factor
        self.kroger_location_id = request.store.kroger_location_id
        by_cook_day = {w.cook_day: i for i, w in enumerate(windows)}
        window_of = [by_cook_day[r.cook_day] for r in recipes]
        data, groceries = await self._problem(
            recipes, window_of, kcal, protein, request, windows, analysis
        )
        slots = {(slot.day, slot.meal_number): s for s, slot in enumerate(data.slots)}
        placed = [m for m in meals if (m.day, m.meal_number) in slots]
        data = replace(
            data,
            pinned={slots[(m.day, m.meal_number)]: m.recipe for m in placed},
            fixed_portions={
                slots[(m.day, m.meal_number)]: m.portion for m in placed if m.portion is not None
            },
        )
        result = None
        within_margin = True
        for cap in (data.budget_cap_cents, request.budget_cents, UNCAPPED_CENTS):
            result = await asyncio.to_thread(self.solve, _with_cap(data, cap))
            if result is not None:
                break
            within_margin = False
        if result is None:
            return None
        return Candidate(
            recipes=recipes,
            windows=window_of,
            kcal=kcal,
            protein=protein,
            groceries=groceries,
            result=result,
            within_margin=within_margin,
            goal_miss=_goal_miss(result.avg_kcal, request.daily_kcal)
            + _goal_miss(result.avg_protein_g, request.daily_protein_g),
            missing_dishes=0,
            locked_slots=frozenset((m.day, m.meal_number) for m in placed if m.portion is not None),
        )

    async def _try(
        self,
        drafts: list[DraftRecipe],
        request: PlanRequest,
        windows: list[CookWindow],
        counts: list[int],
        terms: list[str],
        analysis: RequestAnalysis,
        kept_dishes: list[list[DraftRecipe]] | None = None,
        locked: Sequence[LockedMeal] = (),
    ) -> Attempt:
        feedback: list[str] = []
        by_day = {w.cook_day: i for i, w in enumerate(windows)}
        per_window: list[list[DraftRecipe]] = [[] for _ in windows]
        kept_dishes = kept_dishes or [[] for _ in windows]
        for recipe in drafts:
            w = by_day.get(recipe.cook_day)
            if w is None:
                feedback.append(f"{recipe.name} is on {recipe.cook_day}, which isn't a cook day")
                continue
            issues = recipe_problems(
                recipe,
                equipment=request.equipment,
                restricted_terms=terms,
                needs_freezing=windows[w].needs_freezing,
            )
            if issues:
                feedback.extend(issues)
            else:
                per_window[w].append(recipe)

        recipes: list[DraftRecipe] = []
        window_of: list[int] = []
        missing = 0
        for w, (window, wanted) in enumerate(zip(windows, counts, strict=True)):
            # Kept dishes stay; new ones share what's left of the session's hands-on time.
            pinned = kept_dishes[w]
            left = request.session_minutes - sum(r.active_minutes for r in pinned)
            fitted, dropped = fit_session_time(per_window[w][: wanted - len(pinned)], left)
            kept = [*pinned, *fitted]
            for r in dropped:
                feedback.append(
                    f"{window.cook_day:%A}'s dishes take more than {request.session_minutes} "
                    f"hands-on minutes together; {r.name} ({r.active_minutes} min) was dropped"
                )
            if len(kept) < wanted:
                feedback.append(
                    f"{window.cook_day:%A} needs {wanted} usable dishes but has {len(kept)}"
                )
                missing += wanted - len(kept)
            if not kept:
                return Attempt(feedback=feedback)
            recipes.extend(kept)
            window_of.extend([w] * len(kept))

        kcal, protein = await self._nutrition(recipes)
        data, groceries = await self._problem(
            recipes, window_of, kcal, protein, request, windows, analysis
        )
        slots = {(slot.day, slot.meal_number): s for s, slot in enumerate(data.slots)}
        index_of = {id(r): i for i, r in enumerate(recipes)}
        pins = {
            slots[(m.day, m.meal_number)]: index_of[id(m.recipe)]
            for m in locked
            if (m.day, m.meal_number) in slots and id(m.recipe) in index_of
        }
        data = replace(data, pinned=pins)
        within_margin = True
        # CP-SAT runs for up to SOLVE_SECONDS; keep it off the event loop.
        result = await asyncio.to_thread(self.solve, data)
        if result is None:
            within_margin = False
            result = await asyncio.to_thread(self.solve, _with_cap(data, request.budget_cents))
        if result is None:
            feedback.append(
                f"Even the smallest portions of these dishes cost more than the "
                f"{dollars(request.budget_cents)} budget. Choose much cheaper ingredients."
            )
            return Attempt(feedback=feedback)
        if not within_margin:
            feedback.append(
                f"These dishes only fit the {dollars(request.budget_cents)} budget with no "
                "buffer for price changes. Choose cheaper ingredients."
            )

        miss = _goal_miss(result.avg_kcal, request.daily_kcal) + _goal_miss(
            result.avg_protein_g, request.daily_protein_g
        )
        if miss > 0:
            feedback.append(
                f"Within budget, portions reach about {result.avg_kcal:.0f} kcal and "
                f"{result.avg_protein_g:.0f} g protein a day, against goals of "
                f"{request.daily_kcal} kcal and {request.daily_protein_g} g. Choose cheap dishes "
                "that get closer (e.g. more protein per dollar)."
            )
        candidate = Candidate(
            recipes=recipes,
            windows=window_of,
            kcal=kcal,
            protein=protein,
            groceries=groceries,
            result=result,
            within_margin=within_margin,
            goal_miss=miss,
            missing_dishes=missing,
            locked_slots=frozenset((data.slots[s].day, data.slots[s].meal_number) for s in pins),
        )
        return Attempt(candidate, feedback, fits=not feedback)

    async def _problem(
        self,
        recipes: list[DraftRecipe],
        window_of: list[int],
        kcal: list[int],
        protein: list[int],
        request: PlanRequest,
        windows: list[CookWindow],
        analysis: RequestAnalysis,
    ) -> tuple[SolverInput, list[GroceryLine]]:
        """Price the dishes' groceries and set up the solver, capped at the budget's margin."""
        store_packages = await self._store_packages(recipes, analysis)
        groceries = self._groceries(recipes, analysis, store_packages)
        index = {g.key: g for g in groceries}
        data = SolverInput(
            recipes=[
                SolverRecipe(
                    window=window_of[r],
                    kcal_per_serving=kcal[r],
                    protein_g_per_serving=protein[r],
                    grams_per_serving=self._grams(recipe, index),
                )
                for r, recipe in enumerate(recipes)
            ],
            items=[
                SolverItem(
                    key=g.key,
                    package_grams=g.package.grams,
                    package_price_cents=0 if g.staple else g.package.price_cents,
                    on_hand_grams=g.on_hand_grams,
                )
                for g in groceries
            ],
            slots=[
                Slot(day, n, w)
                for w, window in enumerate(windows)
                for day in window.days
                for n in range(1, request.meals_per_day + 1)
            ],
            daily_kcal=request.daily_kcal,
            daily_protein_g=request.daily_protein_g,
            budget_cap_cents=math.floor(request.budget_cents * self.settings.budget_safety_margin),
        )
        return data, groceries

    async def _nutrition(self, recipes: list[DraftRecipe]) -> tuple[list[int], list[int]]:
        started = time.monotonic()
        lookup = await self.nutrition.lookup_many(
            [ing.name for recipe in recipes for ing in recipe.ingredients],
            timeout=self.match_seconds_left,
        )
        self.match_seconds_left = max(0.0, self.match_seconds_left - (time.monotonic() - started))
        self.nutrition_input_tokens += lookup.input_tokens
        self.nutrition_output_tokens += lookup.output_tokens
        found = lookup.values
        _measure(recipes, lookup)
        kcal, protein = [], []
        for recipe in recipes:
            k = p = 0.0
            for ing in recipe.ingredients:
                per = _per_100g(ing, found.get(nutrient_key(ing.name)))
                k += serving_grams(ing) * max(0.0, per.kcal_per_100g) / 100
                p += serving_grams(ing) * max(0.0, per.protein_g_per_100g) / 100
            kcal.append(max(1, round(k)))
            protein.append(round(p))
        return kcal, protein

    @staticmethod
    def _key(ing: DraftIngredient) -> str:
        if ing.price_key and ing.price_key in bls_items():
            return f"bls:{ing.price_key}"
        return "name:" + " ".join(words(ing.name))

    async def _store_packages(
        self, recipes: list[DraftRecipe], analysis: RequestAnalysis
    ) -> dict[str, Package]:
        """Packages priced from the user's receipt or the Kroger store, by grocery line key.

        A receipt price wins: it's what this user paid at their store. Lines without one get
        the Kroger shelf price when the plan is for a Kroger store. Anything not found here
        falls back to BLS or Claude's estimate in `_groceries`.
        """
        by_key: dict[str, list[DraftIngredient]] = {}
        for recipe in recipes:
            for ing in recipe.ingredients:
                by_key.setdefault(self._key(ing), []).append(ing)

        packages: dict[str, Package] = {}
        to_look_up: list[tuple[str, DraftIngredient]] = []
        for key, ings in by_key.items():
            # Any of the line's names can match a receipt ("whole milk" and "milk" are one line).
            receipt = next(
                (
                    found
                    for i in ings
                    for name in (i.inventory_name or "", i.name)
                    if (found := self.receipt_prices.get(name_key(name))) is not None
                ),
                None,
            )
            ing = ings[0]
            if receipt is not None:
                packages[key] = Package(
                    grams=receipt.grams,
                    price_cents=receipt.price_cents,
                    label=receipt.label,
                    source=PriceSource.RECEIPT,
                    category=ing.category,
                )
            elif not (analysis.staples_on_hand and is_staple(ing.name)):
                to_look_up.append((key, ing))

        if self.kroger is None or not self.kroger_location_id or not to_look_up:
            return packages
        kroger, location = self.kroger, self.kroger_location_id
        limit = asyncio.Semaphore(KROGER_CONCURRENCY)

        async def look_up(key: str, ing: DraftIngredient) -> None:
            async with limit:
                try:
                    found = await kroger.price(location, ing.name)
                except KrogerError as e:
                    # One missing price shouldn't stop the plan; BLS or the estimate covers it.
                    logger.warning("kroger price for %r failed: %s", ing.name, e)
                    return
            if found is not None:
                packages[key] = Package(
                    grams=found.grams,
                    price_cents=found.price_cents,
                    label=found.label[:32],
                    source=PriceSource.KROGER,
                    category=ing.category,
                )

        await asyncio.gather(*(look_up(key, ing) for key, ing in to_look_up))
        return packages

    def _groceries(
        self,
        recipes: list[DraftRecipe],
        analysis: RequestAnalysis,
        store_packages: Mapping[str, Package] | None = None,
    ) -> list[GroceryLine]:
        kitchen = {" ".join(words(i.name)): i for i in analysis.inventory}
        lines: dict[str, GroceryLine] = {}
        for recipe in recipes:
            for ing in recipe.ingredients:
                key = self._key(ing)
                if key not in lines:
                    lines[key] = GroceryLine(
                        key=key,
                        name=ing.name.strip().capitalize(),
                        package=(store_packages or {}).get(key)
                        or scaled(
                            package_for(
                                ing.price_key,
                                est_grams=ing.est_package_grams,
                                est_price_cents=ing.est_package_price_cents,
                                est_label=ing.est_package_label,
                                category=ing.category,
                                latest_prices=self.latest_prices,
                            ),
                            self.price_factor,
                        ),
                        staple=analysis.staples_on_hand and is_staple(ing.name),
                        unit=ing.unit,
                        grams_per_unit=ing.grams_per_unit,
                    )
                inv = " ".join(words(ing.inventory_name or ""))
                if inv in kitchen:
                    # Each kitchen item counts once, toward the first line that uses it.
                    item = kitchen.pop(inv)
                    line = lines[key]
                    line.on_hand_grams += max(0, round(item.grams))
                    line.kitchen_items += 1
                    single = line.kitchen_items == 1
                    line.on_hand_quantity = item.quantity if single else None
                    line.on_hand_unit = item.unit if single else None
        return list(lines.values())

    def _grams(self, recipe: DraftRecipe, index: dict[str, GroceryLine]) -> dict[str, int]:
        grams: dict[str, int] = {}
        for ing in recipe.ingredients:
            key = self._key(ing)
            grams[key] = grams.get(key, 0) + serving_grams(ing)
        return grams

    @staticmethod
    def _notes(best: Candidate, request: PlanRequest) -> list[str]:
        budget = dollars(request.budget_cents)
        over = best.result.total_cents - request.budget_cents
        if over > 0:
            # Only a swap goes over budget; the goals no longer hinge on the budget then.
            total = dollars(best.result.total_cents)
            return [f"This week is {dollars(over)} over your {budget} budget, at {total}."]
        notes = []
        if _goal_miss(best.result.avg_protein_g, request.daily_protein_g) > 0:
            notes.append(
                f"{budget} gets you about {best.result.avg_protein_g:.0f} g of protein a day "
                f"(goal {request.daily_protein_g} g)."
            )
        if _goal_miss(best.result.avg_kcal, request.daily_kcal) > 0:
            notes.append(
                f"{budget} gets you about {best.result.avg_kcal:,.0f} kcal a day "
                f"(goal {request.daily_kcal:,})."
            )
        if not best.within_margin:
            notes.append(
                f"This plan uses {dollars(best.result.total_cents)} of {budget}, with less "
                "room than usual for price changes."
            )
        if best.missing_dishes:
            notes.append("Some cook days have fewer dishes than planned.")
        return notes


def _kept_dishes(
    windows: list[CookWindow], locked: Sequence[LockedMeal]
) -> tuple[list[list[DraftRecipe]], list[LockedMeal]]:
    """The locked meals' dishes by window, and the locked meals that can keep their dish.

    A meal keeps its dish only when the dish's cook day is still the cook day of the window
    the meal falls in, so its food is cooked before it's eaten.
    """
    by_day = {d: w for w, window in enumerate(windows) for d in window.days}
    kept: list[list[DraftRecipe]] = [[] for _ in windows]
    usable: list[LockedMeal] = []
    for meal in locked:
        w = by_day.get(meal.day)
        if w is None or windows[w].cook_day != meal.recipe.cook_day:
            continue
        if not any(r is meal.recipe for r in kept[w]):
            kept[w].append(meal.recipe)
        usable.append(meal)
    return kept, usable


def _per_100g(ing: DraftIngredient, usda: Nutrients | None) -> Nutrients:
    """USDA's values when it has a match that's close to Claude's estimate, else the estimate."""
    estimate = Nutrients(ing.est_kcal_per_100g, ing.est_protein_g_per_100g)
    if usda is None:
        return estimate
    if not agrees(usda, estimate):
        logger.warning(
            "USDA values for %r (%g kcal, %g g protein) are far from the estimate (%g, %g); "
            "using the estimate",
            ing.name,
            usda.kcal_per_100g,
            usda.protein_g_per_100g,
            estimate.kcal_per_100g,
            estimate.protein_g_per_100g,
        )
        return estimate
    return usda


def _measure(recipes: Sequence[DraftRecipe], lookup: NutritionLookup) -> None:
    """Set each ingredient's grams per unit from USDA's household measures where USDA has the
    unit ("1 cup" of rice, "1 large" egg). Claude's estimate stays otherwise, and when the
    USDA match's nutrition is far from Claude's estimate (likely the wrong food, see `agrees`).
    """
    for recipe in recipes:
        for ing in recipe.ingredients:
            key = nutrient_key(ing.name)
            usda = lookup.values.get(key)
            estimate = Nutrients(ing.est_kcal_per_100g, ing.est_protein_g_per_100g)
            if usda is None or not agrees(usda, estimate):
                continue
            found = usda_grams_per_unit(
                ing.unit, ing.name, ing.grams_per_unit, lookup.portions.get(key, ())
            )
            if found is not None:
                ing.grams_per_unit = found


def serving_grams(ing: DraftIngredient) -> int:
    """Whole grams in one serving. The solver, nutrition and the saved recipe all use this."""
    return max(1, round(ing.grams_per_serving))


def kitchen_inventory(
    given: Sequence[InventoryItem], estimated: Sequence[InventoryWeight]
) -> list[InventoryWeight]:
    """The kitchen items the plan can use, with the amount the user confirmed on A2.

    Only items the user gave are credited, whatever Claude returned. An amount with a weight
    or volume unit ("5 lb", "1 gal") is converted exactly; Claude's estimate is only used for
    counts and containers ("6", "1 bag").
    """
    by_name = {" ".join(words(i.name)): i for i in estimated}
    items: list[InventoryWeight] = []
    for item in given:
        exact = (
            size_grams(f"{item.quantity:g} {item.unit}") if item.quantity and item.unit else None
        )
        guess = by_name.get(" ".join(words(item.name)))
        if exact is None and guess is None:
            continue
        items.append(
            InventoryWeight(
                name=guess.name if guess else item.name,
                grams=exact if exact is not None else guess.grams,
                quantity=item.quantity,
                unit=item.unit,
            )
        )
    return items


# Units with a fixed weight. Claude's grams_per_unit for these is ignored.
MASS_UNITS = {
    "g": 1.0,
    "gram": 1.0,
    "grams": 1.0,
    "kg": 1000.0,
    "oz": 28.35,
    "ounce": 28.35,
    "ounces": 28.35,
    "lb": 453.6,
    "lbs": 453.6,
    "pound": 453.6,
    "pounds": 453.6,
}


def display_unit(unit: str, grams_per_unit: float) -> tuple[str, float]:
    """The unit amounts are shown in, and grams in one. Grams when Claude's unit is unusable."""
    unit = " ".join(unit.split())[:32]
    fixed = MASS_UNITS.get(unit.lower().rstrip("."))
    if fixed is not None:
        return unit, fixed
    if not unit or not grams_per_unit > 0:
        return "g", 1.0
    return unit, grams_per_unit


def kitchen_unit(line: GroceryLine, used_grams: float) -> tuple[str, float]:
    """The unit to show what a recipe uses from the kitchen in, and grams in one.

    The unit the user gave on A2 ("3", "2.5 lb", "1 bag") when the use is at least a quarter of
    one, else the recipe's unit, so 300 g from a 10 kg bag of rice reads "1½ cups", not a sliver
    of a bag. Assumed staples and items with no quantity use the recipe's unit too.
    """
    if line.on_hand_quantity and line.on_hand_grams:
        per = line.on_hand_grams / line.on_hand_quantity
        if used_grams >= per / 4:
            return (line.on_hand_unit or "").strip()[:32], per
    return display_unit(line.unit, line.grams_per_unit)


def _with_cap(data: SolverInput, cap: int) -> SolverInput:
    return replace(data, budget_cap_cents=cap)


def fill_plan(plan: MealPlan, best: Candidate, notes: list[str]) -> None:
    result = best.result
    recipes = [
        Recipe(
            position=r,
            name=draft.name,
            cook_day=draft.cook_day,
            batch_servings=result.servings[r],
            kcal_per_serving=best.kcal[r],
            protein_g_per_serving=best.protein[r],
            active_minutes=draft.active_minutes,
            needs_freezing=any(
                (m.slot.day - draft.cook_day).days >= FRIDGE_DAYS
                for m in result.meals
                if m.recipe == r
            ),
            ingredients=[
                {
                    "name": ing.name,
                    "grams_per_serving": serving_grams(ing),
                    # Exact (servings are quarter steps), so the batches add up to what
                    # the solver bought packages for.
                    "grams": serving_grams(ing) * result.servings[r],
                    # The app shows grams / grams_per_unit in this unit: "6 eggs", "1½ cups".
                    "unit": unit,
                    "grams_per_unit": per,
                }
                for ing in draft.ingredients
                for unit, per in [display_unit(ing.unit, ing.grams_per_unit)]
            ],
            steps=draft.steps,
            draft=draft.model_dump(mode="json"),
        )
        for r, draft in enumerate(best.recipes)
    ]
    meals = [
        PlannedMeal(
            date=m.slot.day,
            meal_number=m.slot.meal_number,
            recipe=recipes[m.recipe],
            portion=m.portion,
            freeze=(m.slot.day - best.recipes[m.recipe].cook_day).days >= FRIDGE_DAYS,
            locked=(m.slot.day, m.slot.meal_number) in best.locked_slots,
        )
        for m in result.meals
    ]
    needed: dict[str, float] = {}
    for m in result.meals:
        for ing in best.recipes[m.recipe].ingredients:
            key = PlanGenerator._key(ing)
            needed[key] = needed.get(key, 0) + serving_grams(ing) * m.portion

    grocery_items = []
    for line in best.groceries:
        bought = result.packages.get(line.key, 0)
        if line.staple or line.on_hand_grams:
            used = min(needed.get(line.key, 0), line.on_hand_grams or math.inf)
            unit, per = kitchen_unit(line, used)
            grocery_items.append(
                GroceryItem(
                    name=line.name,
                    category=line.package.category,
                    # Grams, as before, so app builds from before display units still read it.
                    quantity=round(used),
                    unit="g",
                    display_unit=unit,
                    display_grams_per_unit=per,
                    price_cents=0,
                    price_source=PriceSource.IN_KITCHEN,
                    in_kitchen=True,
                )
            )
        if bought and not line.staple:
            grocery_items.append(
                GroceryItem(
                    name=line.name,
                    category=line.package.category,
                    quantity=bought,
                    unit=line.package.label,
                    price_cents=bought * line.package.price_cents,
                    price_source=line.package.source,
                    in_kitchen=False,
                )
            )

    plan.recipes = recipes
    plan.meals = meals
    plan.grocery_items = grocery_items
    plan.est_total_cents = sum(g.price_cents for g in grocery_items)
    plan.avg_kcal = round(result.avg_kcal)
    plan.avg_protein_g = round(result.avg_protein_g)
    plan.notes = notes
    plan.status = PlanStatus.READY
    plan.error = None


async def _latest_prices(
    session: AsyncSession, generator: PlanGenerator, plan_id: uuid.UUID
) -> dict[str, int]:
    """Refreshed BLS prices, or {} (the catalog's seed prices) if they can't be read."""
    latest: dict[str, int] = {}
    try:
        if generator.refresh_prices is not None:
            await generator.refresh_prices(session)
        latest = await GroceryPriceRepository(session).unit_prices()
    except Exception:
        # Stale prices beat no plan.
        logger.exception("plan %s: couldn't read grocery prices; using seed prices", plan_id)
    # Don't hold a transaction open through the Claude calls.
    await session.rollback()
    return latest


async def plan_receipt_prices(
    session: AsyncSession, user_id: uuid.UUID, request: PlanRequest
) -> tuple[dict[str, ReceiptPrice], list[ReceiptPrice]]:
    """The receipt prices a plan uses, and the ones that say how its store compares with BLS.

    Receipts from the same store in the last 60 days come first; the plan's own scans (the
    user's own only) override them, whatever store their receipts are from.
    """
    rows = await remembered_prices(session, user_id, request.store.name, request.scan_ids)
    scans = await InventoryScanRepository(session).many_for_user(request.scan_ids, user_id)
    scans.sort(key=lambda s: s.created_at)
    # Lines whose size the user confirmed on A2 take that size, and are remembered from now on.
    items = confirmed_scan_items(scans, request.inventory)
    await save_confirmed_prices(session, user_id, items, request.store.name)
    current = receipt_prices(item for _, item in items)
    # The factor's samples stay in purchase order, so the latest price of each BLS item counts.
    return {**as_prices(rows), **current}, [as_price(row) for row in rows]


async def _locked_meals(repo: MealPlanRepository, plan: MealPlan) -> tuple[list[LockedMeal], int]:
    """A re-plan's locked meals from the plan it re-plans, and how many can't be kept.

    Recipes saved before re-plans existed have no draft, so their meals can't be kept.
    """
    if plan.replan_of_id is None:
        return [], 0
    source = await repo.get_with_children(plan.replan_of_id)
    if source is None:
        return [], 0
    drafts: dict[uuid.UUID, DraftRecipe] = {}
    locked: list[LockedMeal] = []
    unkeepable = 0
    recipes = {r.id: r for r in source.recipes}
    for meal in source.meals:
        if not meal.locked:
            continue
        recipe = recipes.get(meal.recipe_id)
        if recipe is None or recipe.draft is None:
            unkeepable += 1
            continue
        if recipe.id not in drafts:
            drafts[recipe.id] = DraftRecipe.model_validate(recipe.draft)
        locked.append(LockedMeal(meal.date, meal.meal_number, drafts[recipe.id]))
    return locked, unkeepable


async def generate_plan(
    session: AsyncSession, plan_id: uuid.UUID, generator: PlanGenerator
) -> None:
    """Fill in a pending plan, or mark it failed with a message for the user."""
    repo = MealPlanRepository(session)
    plan = await repo.get(plan_id)
    if plan is None or plan.status != PlanStatus.PENDING:
        logger.info("plan %s is not pending; skipping", plan_id)
        return
    request = PlanRequest.model_validate(plan.inputs)
    week_start = plan.week_start
    user_id = plan.user_id
    error: str | None = None
    best = notes = None
    locked: list[LockedMeal] = []
    unkeepable = 0
    try:
        # Covers every read too. The worker's job timeout is this plus a margin, so a slow
        # plan is marked failed below instead of being cancelled and left pending; and inside
        # the try, a failed read marks the plan failed too.
        async with asyncio.timeout(generator.settings.plan_deadline_seconds):
            locked, unkeepable = await _locked_meals(repo, plan)
            receipts, store_samples = await plan_receipt_prices(session, user_id, request)
            latest_prices = await _latest_prices(session, generator, plan_id)
            best, notes = await generator.generate(
                request,
                week_start,
                latest_prices,
                locked,
                receipts,
                store_factor(store_samples, latest_prices),
            )
            kept = len(best.locked_slots)
            if kept < len(locked) + unkeepable:
                notes = [
                    *notes,
                    f"{len(locked) + unkeepable - kept} locked meals couldn't be kept this time.",
                ]
    except PlanGenerationError as e:
        error = str(e)
    except TimeoutError:
        logger.error("plan %s ran past its deadline", plan_id)
        error = "Making your plan took too long. Try again."
    except Exception:
        logger.exception("plan %s failed", plan_id)
        error = "Something went wrong making your plan. Try again."

    # A deadline can interrupt the price refresh mid-transaction; start clean before saving.
    await session.rollback()
    plan = await repo.get_with_children(plan_id)
    if plan is None or plan.status != PlanStatus.PENDING:
        # Gone, or failed as lost while this ran (see plan._fail_lost_plans).
        logger.info("plan %s is no longer pending; not saving", plan_id)
        return
    plan.claude_input_tokens = generator.drafter.input_tokens
    plan.claude_output_tokens = generator.drafter.output_tokens
    if best is None:
        plan.status = PlanStatus.FAILED
        plan.error = error
    else:
        fill_plan(plan, best, notes or [])
        if generator.analysis is not None:
            plan.analysis = generator.analysis.model_dump(mode="json")
    await session.commit()
    # The plan's token columns are the recipe model's; USDA matching runs on the fast model.
    logger.info(
        "plan %s %s; claude tokens in=%s out=%s; usda matching tokens in=%s out=%s",
        plan_id,
        plan.status,
        plan.claude_input_tokens,
        plan.claude_output_tokens,
        generator.nutrition_input_tokens,
        generator.nutrition_output_tokens,
    )


async def run_plan_job(
    sessionmaker: async_sessionmaker[AsyncSession],
    plan_id: uuid.UUID,
    make_generator: Callable[[], PlanGenerator],
) -> None:
    async with sessionmaker() as session:
        try:
            generator = make_generator()
        except PlanGenerationError as e:
            plan = await MealPlanRepository(session).get(plan_id)
            if plan is not None and plan.status == PlanStatus.PENDING:
                plan.status = PlanStatus.FAILED
                plan.error = str(e)
                await session.commit()
            return
        await generate_plan(session, plan_id, generator)
