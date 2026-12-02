import uuid
from typing import Annotated

from fastapi import APIRouter, HTTPException, Query, status

from app.api.deps import CurrentUserDep, PlanPricerDep, PlanQueueDep, SessionDep, SettingsDep
from app.schemas.plan import (
    MealLockUpdate,
    MealSwapRequest,
    PastRecipeRead,
    PlanDefaults,
    PlannedMealRead,
    PlanRead,
    PlanRequest,
    QuotaRead,
    ReplanRequest,
    TimeZone,
)
from app.services import plan as plan_service
from app.services import plan_swap

router = APIRouter(prefix="/plans", tags=["plans"])

TzQuery = Annotated[TimeZone, Query(description="The user's IANA time zone, e.g. America/New_York")]

_NOT_FOUND = HTTPException(status.HTTP_404_NOT_FOUND, "Plan not found")


_SCAN_NOT_USABLE = HTTPException(
    status.HTTP_422_UNPROCESSABLE_CONTENT, "A kitchen scan in this plan wasn't found."
)


@router.post("", response_model=PlanRead, status_code=status.HTTP_202_ACCEPTED)
async def create_plan(
    body: PlanRequest,
    user: CurrentUserDep,
    session: SessionDep,
    settings: SettingsDep,
    queue: PlanQueueDep,
) -> PlanRead:
    """Start making a plan. It comes back pending; poll `GET /plans/{id}` until it's ready."""
    try:
        plan = await plan_service.request_plan(session, user, settings, queue, body)
    except plan_service.ScanNotUsableError:
        raise _SCAN_NOT_USABLE from None
    except plan_service.QuotaExceededError as e:
        raise HTTPException(
            status.HTTP_429_TOO_MANY_REQUESTS,
            {
                "message": "You've used this week's plan.",
                "resets_at": e.resets_at.isoformat(),
                "pending_plan_id": str(e.pending_plan_id) if e.pending_plan_id else None,
            },
        ) from None
    return PlanRead.model_validate(plan)


@router.get("/quota", response_model=QuotaRead)
async def read_quota(
    tz: TzQuery, user: CurrentUserDep, session: SessionDep, settings: SettingsDep
) -> QuotaRead:
    quota = await plan_service.get_quota(session, user, settings, tz)
    return QuotaRead(
        used=quota.used, limit=quota.limit, remaining=quota.remaining, resets_at=quota.resets_at
    )


@router.get("/defaults", response_model=PlanDefaults)
async def read_defaults(user: CurrentUserDep, session: SessionDep) -> PlanDefaults:
    return PlanDefaults(inputs=await plan_service.plan_defaults(session, user))


@router.get("/current", response_model=PlanRead)
async def read_current_plan(
    user: CurrentUserDep,
    session: SessionDep,
    tz: Annotated[
        TimeZone | None,
        Query(description="With the user's time zone, a plan that has ended isn't current"),
    ] = None,
) -> PlanRead:
    """The latest ready plan; 404 when there's none (or, with `tz`, none still running)."""
    try:
        return PlanRead.model_validate(await plan_service.current_plan(session, user, tz))
    except plan_service.PlanNotFoundError:
        raise _NOT_FOUND from None


@router.get("/{plan_id}", response_model=PlanRead)
async def read_plan(
    plan_id: uuid.UUID, user: CurrentUserDep, session: SessionDep, settings: SettingsDep
) -> PlanRead:
    try:
        plan = await plan_service.get_plan(session, user, plan_id, settings)
        return PlanRead.model_validate(plan)
    except plan_service.PlanNotFoundError:
        raise _NOT_FOUND from None


@router.patch("/{plan_id}/meals/{meal_id}", response_model=PlannedMealRead)
async def update_meal(
    plan_id: uuid.UUID,
    meal_id: uuid.UUID,
    body: MealLockUpdate,
    user: CurrentUserDep,
    session: SessionDep,
) -> PlannedMealRead:
    try:
        meal = await plan_service.set_meal_locked(session, user, plan_id, meal_id, body.locked)
    except plan_service.PlanNotFoundError:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "Meal not found") from None
    return PlannedMealRead.model_validate(meal)


_MEAL_NOT_FOUND = HTTPException(status.HTTP_404_NOT_FOUND, "Meal not found")


@router.get("/{plan_id}/meals/{meal_id}/past-recipes", response_model=list[PastRecipeRead])
async def read_past_recipes(
    plan_id: uuid.UUID, meal_id: uuid.UUID, user: CurrentUserDep, session: SessionDep
) -> list[PastRecipeRead]:
    """Recipes that could replace this meal's dish: this plan's other dishes first, then the
    user's earlier plans' recipes (re-planned ones included), newest first.

    Each says why it can't, if it can't. Going over budget doesn't block a swap.
    """
    try:
        found = await plan_swap.past_recipes(session, user, plan_id, meal_id)
    except plan_swap.SwapNotFoundError:
        raise _MEAL_NOT_FOUND from None
    except plan_swap.SwapNotAllowedError as e:
        raise HTTPException(status.HTTP_409_CONFLICT, str(e)) from None
    return [
        PastRecipeRead(
            id=p.recipe.id,
            name=p.recipe.name,
            kcal_per_serving=p.recipe.kcal_per_serving,
            protein_g_per_serving=p.recipe.protein_g_per_serving,
            active_minutes=p.recipe.active_minutes,
            week_start=p.week_start,
            in_this_plan=p.in_this_plan,
            problems=p.problems,
        )
        for p in found
    ]


@router.post("/{plan_id}/meals/{meal_id}/swap", response_model=PlanRead)
async def swap_meal(
    plan_id: uuid.UUID,
    meal_id: uuid.UUID,
    body: MealSwapRequest,
    user: CurrentUserDep,
    session: SessionDep,
    pricer: PlanPricerDep,
) -> PlanRead:
    """Swap the meal's dish for another recipe, in every unlocked meal of its cook day's batch,
    and re-price the week under the same budget cap when it fits. Over budget, the swap still
    goes through and the plan's notes say by how much. Free: no Claude call, no quota.

    422 with the reasons when the recipe doesn't fit (never-include, equipment, freezing,
    cook time); 409 when the week changed meanwhile. The plan is then left as it was.
    """
    try:
        plan = await plan_swap.swap_meal(session, user, pricer, plan_id, meal_id, body.recipe_id)
    except plan_swap.SwapNotFoundError:
        raise _MEAL_NOT_FOUND from None
    except plan_swap.SwapNotAllowedError as e:
        raise HTTPException(status.HTTP_409_CONFLICT, str(e)) from None
    except plan_swap.SwapBlockedError as e:
        raise HTTPException(
            status.HTTP_422_UNPROCESSABLE_CONTENT,
            {"message": e.reasons[0], "reasons": e.reasons},
        ) from None
    return PlanRead.model_validate(plan)


@router.post("/{plan_id}/replan", response_model=PlanRead, status_code=status.HTTP_202_ACCEPTED)
async def replan(
    plan_id: uuid.UUID,
    body: ReplanRequest,
    user: CurrentUserDep,
    session: SessionDep,
    settings: SettingsDep,
    queue: PlanQueueDep,
) -> PlanRead:
    """A new plan for the same week that keeps the locked meals. Unlimited accounts only.

    It comes back pending, like `POST /plans`.
    """
    try:
        plan = await plan_service.replan(
            session, user, settings, queue, plan_id, body.tz, body.answers
        )
    except plan_service.PlanNotFoundError:
        raise _NOT_FOUND from None
    except plan_service.ScanNotUsableError:
        raise _SCAN_NOT_USABLE from None
    except plan_service.PlanNotReadyError:
        raise HTTPException(status.HTTP_409_CONFLICT, "Only a finished plan can be re-planned.")
    except plan_service.PlanInProgressError as e:
        raise HTTPException(
            status.HTTP_409_CONFLICT,
            {
                "message": "A new plan for this week is already being made.",
                "pending_plan_id": str(e.pending_plan_id),
            },
        ) from None
    except plan_service.QuotaExceededError as e:
        raise HTTPException(
            status.HTTP_429_TOO_MANY_REQUESTS,
            {
                "message": "Re-plans aren't included on this account.",
                "resets_at": e.resets_at.isoformat(),
                "pending_plan_id": None,
            },
        ) from None
    return PlanRead.model_validate(plan)
