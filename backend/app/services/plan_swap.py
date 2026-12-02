"""Swapping a dish on A5 for one of the user's past recipes, with no Claude call.

The user taps a meal and picks a recipe from one of their earlier plans. The recipe is copied
into this plan, cooked on the cook day of the meal's window, and takes the place of the meal's
dish in every unlocked meal of that window that ate it (one batch is one dish). Locked meals
keep their dish and portion, so the old dish stays when a locked meal still eats it.

The copy is checked again against this plan's never-include terms, equipment, freezing and
hands-on time, then the solver re-runs with every meal's dish fixed, re-pricing the week under
the same budget cap (the safety margin). A swap that doesn't fit is blocked and changes
nothing. No Claude call, so swaps don't count against the weekly plan quota.
"""

import logging
import uuid
from dataclasses import dataclass
from datetime import date

from sqlalchemy.ext.asyncio import AsyncSession

from app.models.meal_plan import MealPlan, PlanStatus
from app.models.planned_meal import PlannedMeal
from app.models.recipe import Recipe
from app.models.user import User
from app.repositories.grocery_price import GroceryPriceRepository
from app.repositories.meal_plan import MealPlanRepository
from app.repositories.recipe import RecipeRepository
from app.repositories.user import UserRepository
from app.schemas.plan import PlanRequest
from app.services.plan_generation import (
    FixedMeal,
    PlanGenerator,
    dollars,
    fill_plan,
    plan_receipt_prices,
)
from app.services.planning_rules import CookWindow, cook_windows
from app.services.pricing import store_factor
from app.services.recipe_ai import DraftRecipe, RequestAnalysis
from app.services.recipe_checks import recipe_problems, words

logger = logging.getLogger(__name__)


class SwapNotFoundError(Exception):
    """The plan, the meal or the past recipe isn't this user's."""


class SwapNotAllowedError(Exception):
    """The plan or meal can't take a swap: not ready, locked, or made before swaps existed."""


class SwapBlockedError(Exception):
    """The past recipe doesn't fit this plan. `reasons` say why, for the user."""

    def __init__(self, reasons: list[str]) -> None:
        super().__init__("; ".join(reasons))
        self.reasons = reasons


@dataclass(frozen=True)
class PastRecipe:
    recipe: Recipe
    # The week of the plan it was last in.
    week_start: date
    # Why it can't go into this meal, or [] when it can (the budget is only checked on swap).
    problems: list[str]


@dataclass
class _Swap:
    """A ready plan, the meal being swapped, and what the checks and solver need."""

    plan: MealPlan
    meal: PlannedMeal
    request: PlanRequest
    analysis: RequestAnalysis
    windows: list[CookWindow]
    window: CookWindow
    drafts: dict[uuid.UUID, DraftRecipe]
    # The old dish's unlocked meals in the window, which take the new dish.
    moving: list[PlannedMeal]
    # The old dish stays when a locked meal (or one outside the window) still eats it.
    keep_old: bool


def _name_key(name: str) -> str:
    return " ".join(words(name))


def _analysis(plan: MealPlan, request: PlanRequest) -> RequestAnalysis:
    """What Claude read from the plan's request, or, for plans made before it was kept, the
    never-include tags as given with staples on hand and no kitchen items (so nothing is
    priced as free that wasn't)."""
    if plan.analysis:
        return RequestAnalysis.model_validate(plan.analysis)
    return RequestAnalysis(
        restricted_terms=request.restricted_ingredients,
        dish_count=None,
        staples_on_hand=True,
        taste_notes="",
        inventory=[],
    )


async def _load(session: AsyncSession, user: User, plan_id: uuid.UUID, meal_id: uuid.UUID) -> _Swap:
    plan = await MealPlanRepository(session).get_for_user(plan_id, user.id)
    if plan is None:
        raise SwapNotFoundError
    meal = next((m for m in plan.meals if m.id == meal_id), None)
    if meal is None:
        raise SwapNotFoundError
    if plan.status != PlanStatus.READY:
        raise SwapNotAllowedError("Only a finished plan can swap meals.")
    if meal.locked:
        raise SwapNotAllowedError("This meal is locked. Unlock it to swap it.")
    if any(r.draft is None for r in plan.recipes):
        raise SwapNotAllowedError("This plan was made before swaps, so its meals can't be swapped.")

    request = PlanRequest.model_validate(plan.inputs)
    windows = cook_windows(plan.week_start, request.cook_days)
    window = next((w for w in windows if meal.date in w.days), None)
    if window is None:
        raise SwapNotAllowedError("This meal isn't on one of the plan's days.")
    old = meal.recipe_id
    moving = [
        m for m in plan.meals if m.recipe_id == old and not m.locked and m.date in window.days
    ]
    return _Swap(
        plan=plan,
        meal=meal,
        request=request,
        analysis=_analysis(plan, request),
        windows=windows,
        window=window,
        drafts={r.id: DraftRecipe.model_validate(r.draft) for r in plan.recipes},
        moving=moving,
        keep_old=any(m.recipe_id == old for m in plan.meals if m not in moving),
    )


def _problems(swap: _Swap, recipe: Recipe) -> list[str]:
    """Why `recipe` can't take the meal's place, or []. Budget aside."""
    draft = _copy(swap, recipe)
    in_plan = {_name_key(r.name) for r in swap.plan.recipes}
    if _name_key(draft.name) in in_plan:
        return [f"{draft.name} is already in this week's plan."]
    problems = recipe_problems(
        draft,
        equipment=swap.request.equipment,
        restricted_terms=swap.analysis.restricted_terms,
        needs_freezing=swap.window.needs_freezing,
    )
    window_dishes = [
        r
        for r in swap.plan.recipes
        if r.cook_day == swap.window.cook_day and (swap.keep_old or r.id != swap.meal.recipe_id)
    ]
    minutes = sum(r.active_minutes for r in window_dishes) + draft.active_minutes
    if minutes > swap.request.session_minutes:
        problems.append(
            f"{draft.name} would make {swap.window.cook_day:%A}'s cooking {minutes} hands-on "
            f"minutes, over your {swap.request.session_minutes}."
        )
    return problems


def _copy(swap: _Swap, recipe: Recipe) -> DraftRecipe:
    """The past recipe as a dish of this plan, cooked on the meal's cook day."""
    assert recipe.draft is not None
    return DraftRecipe.model_validate(recipe.draft).model_copy(
        update={"cook_day": swap.window.cook_day}
    )


async def past_recipes(
    session: AsyncSession, user: User, plan_id: uuid.UUID, meal_id: uuid.UUID
) -> list[PastRecipe]:
    """The user's past recipes that could replace this meal's dish, one per name (the most
    recent), each with any reason it can't. Dishes already in this plan are left out."""
    swap = await _load(session, user, plan_id, meal_id)
    in_plan = {_name_key(r.name) for r in swap.plan.recipes}
    seen: set[str] = set()
    found: list[PastRecipe] = []
    for recipe, week_start in await RecipeRepository(session).past_for_user(user.id, plan_id):
        key = _name_key(recipe.name)
        if key in seen or key in in_plan:
            continue
        seen.add(key)
        found.append(PastRecipe(recipe, week_start, _problems(swap, recipe)))
    return found


async def _prices(
    session: AsyncSession, user: User, request: PlanRequest
) -> tuple[dict, dict[str, int], float | None]:
    """Receipt prices, the latest BLS prices and the store factor, as a plan job reads them.

    BLS prices aren't refreshed here (the plan jobs keep them fresh), and the seed prices
    stand in if they can't be read.
    """
    receipts, samples = await plan_receipt_prices(session, user.id, request)
    try:
        latest = await GroceryPriceRepository(session).unit_prices()
    except Exception:
        logger.exception("swap: couldn't read grocery prices; using seed prices")
        latest = {}
    return receipts, latest, store_factor(samples, latest)


async def swap_meal(
    session: AsyncSession,
    user: User,
    pricer: PlanGenerator,
    plan_id: uuid.UUID,
    meal_id: uuid.UUID,
    recipe_id: uuid.UUID,
) -> MealPlan:
    """Swap the meal's dish for a past recipe and re-price the week. Returns the updated plan.

    Raises SwapBlockedError, changing nothing, when the recipe fails a check or the week
    would go over the budget cap.
    """
    # One swap (or lock change racing a swap) at a time per user.
    await UserRepository(session).lock(user.id)
    swap = await _load(session, user, plan_id, meal_id)
    recipe = await RecipeRepository(session).past_one_for_user(recipe_id, user.id, plan_id)
    if recipe is None:
        raise SwapNotFoundError
    problems = _problems(swap, recipe)
    if problems:
        raise SwapBlockedError(problems)
    new = _copy(swap, recipe)

    old_id = swap.meal.recipe_id
    kept = [r for r in swap.plan.recipes if swap.keep_old or r.id != old_id]
    index = {r.id: i for i, r in enumerate(kept)}
    new_index = len(kept)
    drafts = [swap.drafts[r.id] for r in kept] + [new]
    kcal = [r.kcal_per_serving for r in kept] + [recipe.kcal_per_serving]
    protein = [r.protein_g_per_serving for r in kept] + [recipe.protein_g_per_serving]
    moving = {m.id for m in swap.moving}
    meals = [
        FixedMeal(
            m.date,
            m.meal_number,
            new_index if m.id in moving else index[m.recipe_id],
            m.portion if m.locked else None,
        )
        for m in swap.plan.meals
    ]

    request = swap.request
    receipts, latest, factor = await _prices(session, user, request)
    best = await pricer.reprice(
        request, swap.windows, drafts, kcal, protein, swap.analysis, meals, latest, receipts, factor
    )
    if best is None:
        budget = dollars(request.budget_cents)
        raise SwapBlockedError(
            [f"{new.name} would put this week over your {budget} budget, with room for prices."]
        )
    fill_plan(swap.plan, best, pricer.plan_notes(best, request))
    await session.commit()
    logger.info("plan %s: swapped %d meals to past recipe %s", plan_id, len(moving), recipe_id)
    reloaded = await MealPlanRepository(session).get_for_user(plan_id, user.id)
    assert reloaded is not None
    return reloaded
