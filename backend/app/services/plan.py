"""Meal plan rules: the weekly quota, creating a plan, and reading plans back."""

import logging
import uuid
from dataclasses import dataclass
from datetime import UTC, date, datetime, timedelta
from zoneinfo import ZoneInfo

from sqlalchemy.ext.asyncio import AsyncSession

from app.config import Settings
from app.models.inventory_scan import ScanStatus
from app.models.meal_plan import MealPlan, PlanStatus
from app.models.planned_meal import PlannedMeal
from app.models.user import User
from app.repositories.inventory_scan import InventoryScanRepository
from app.repositories.meal_plan import MealPlanRepository, PlannedMealRepository
from app.repositories.user import UserRepository
from app.schemas.plan import PlanAnswers, PlanInputs, PlanRequest
from app.services.plan_jobs import PlanJobQueue
from app.services.planning_rules import local_today, week_start_on_or_after

logger = logging.getLogger(__name__)


class PlanNotFoundError(Exception):
    pass


class ScanNotUsableError(Exception):
    """A scan in the request isn't this user's, or hasn't finished reading."""


class PlanNotReadyError(Exception):
    """Only a ready plan can be re-planned."""


class PlanInProgressError(Exception):
    """A plan for the same week is still being made."""

    def __init__(self, pending_plan_id: uuid.UUID) -> None:
        super().__init__("A plan for this week is still being made")
        self.pending_plan_id = pending_plan_id


class QuotaExceededError(Exception):
    def __init__(self, resets_at: datetime, pending_plan_id: uuid.UUID | None = None) -> None:
        super().__init__(f"Weekly plan limit reached; resets at {resets_at.isoformat()}")
        self.resets_at = resets_at
        # This week's plan when it's still being made, so a client that lost the first
        # response can find it and wait for it instead of being stuck until the reset.
        self.pending_plan_id = pending_plan_id


@dataclass(frozen=True)
class Quota:
    used: int
    limit: int | None  # None means no limit
    resets_at: datetime

    @property
    def remaining(self) -> int | None:
        return None if self.limit is None else max(0, self.limit - self.used)

    @property
    def exhausted(self) -> bool:
        return self.remaining == 0


# How long past its deadline a pending plan can be before its job counts as lost: a worker that
# was down or restarted mid-plan. The job always ends a plan by its deadline otherwise.
STALE_PLAN_GRACE = timedelta(minutes=5)
STALE_PLAN_ERROR = "We couldn't finish this plan. Try again."


async def _fail_lost_plans(
    session: AsyncSession, user: User, settings: Settings, now: datetime
) -> None:
    """Fail the user's plans whose job was lost, so they stop blocking the week and the quota
    and the app stops waiting on them. Done on read, since the worker may be what's down."""
    cutoff = now - timedelta(seconds=settings.plan_deadline_seconds) - STALE_PLAN_GRACE
    failed = await MealPlanRepository(session).fail_pending_created_before(
        user.id, cutoff, STALE_PLAN_ERROR
    )
    if failed:
        logger.warning("failed %d plans of user %s whose job was lost", failed, user.id)
        await session.commit()


def target_week(tz: str, now: datetime) -> date:
    """The week a new plan is for: the one starting next Sunday, or today on a Sunday."""
    return week_start_on_or_after(local_today(tz, now))


async def get_quota(
    session: AsyncSession, user: User, settings: Settings, tz: str, now: datetime | None = None
) -> Quota:
    """Plans for the week a new plan would be for, failed ones not counted.

    A plan for a week can be made from the Monday before through that Sunday, so the quota
    resets at midnight on Monday, when the next week becomes the one to plan.
    """
    now = now or datetime.now(UTC)
    week_start = target_week(tz, now)
    used = await MealPlanRepository(session).count_for_week(user.id, week_start)
    unlimited = user.id in settings.unlimited_plan_user_ids
    monday = week_start + timedelta(days=1)
    return Quota(
        used=used,
        limit=None if unlimited else settings.plans_per_week,
        resets_at=datetime(monday.year, monday.month, monday.day, tzinfo=ZoneInfo(tz)),
    )


async def request_plan(
    session: AsyncSession,
    user: User,
    settings: Settings,
    queue: PlanJobQueue,
    request: PlanRequest,
    now: datetime | None = None,
) -> MealPlan:
    """Check the quota, then save a pending plan for the target week and queue its job.

    The job (see `plan_generation`) fills in the plan and marks it ready or failed. A pending
    plan counts against the quota; a failed one doesn't.
    """
    now = now or datetime.now(UTC)
    await _check_scans(session, user, request.scan_ids)
    await _fail_lost_plans(session, user, settings, now)
    # Hold the user's row so two requests at once can't both pass the quota check.
    await UserRepository(session).lock(user.id)
    quota = await get_quota(session, user, settings, request.tz, now)
    if quota.exhausted:
        pending = await MealPlanRepository(session).latest_for_user(
            user.id, status=PlanStatus.PENDING
        )
        week_start = target_week(request.tz, now)
        pending_id = pending.id if pending and pending.week_start == week_start else None
        raise QuotaExceededError(quota.resets_at, pending_id)

    plan = MealPlan(
        user_id=user.id,
        week_start=target_week(request.tz, now),
        status=PlanStatus.PENDING,
        inputs=request.model_dump(mode="json"),
        budget_cents=request.budget_cents,
        created_at=now,
        notes=[],
    )
    return await _save_and_queue(session, user, queue, plan)


async def _check_scans(session: AsyncSession, user: User, scan_ids: list[uuid.UUID]) -> None:
    """The scans must be the user's own and finished."""
    if not scan_ids:
        return
    scans = await InventoryScanRepository(session).many_for_user(scan_ids, user.id)
    if len(scans) != len(set(scan_ids)) or any(s.status != ScanStatus.READY for s in scans):
        raise ScanNotUsableError


async def replan(
    session: AsyncSession,
    user: User,
    settings: Settings,
    queue: PlanJobQueue,
    plan_id: uuid.UUID,
    tz: str,
    answers: PlanAnswers | None = None,
    now: datetime | None = None,
) -> MealPlan:
    """Make a new plan for the same week, keeping the locked meals.

    It uses `answers` when given (the flow's answers, edited from the plan's), else the plan's
    own answers.

    Only unlimited accounts can re-plan; everyone else gets one plan a week. The new plan
    counts toward the week like any other, and the old one stays as it was.
    """
    now = now or datetime.now(UTC)
    await _fail_lost_plans(session, user, settings, now)
    await UserRepository(session).lock(user.id)
    repo = MealPlanRepository(session)
    source = await repo.get_for_user(plan_id, user.id)
    if source is None:
        raise PlanNotFoundError
    if source.status != PlanStatus.READY:
        raise PlanNotReadyError
    if user.id not in settings.unlimited_plan_user_ids:
        quota = await get_quota(session, user, settings, tz, now)
        raise QuotaExceededError(quota.resets_at)
    pending = await repo.pending_for_week(user.id, source.week_start)
    if pending is not None:
        raise PlanInProgressError(pending.id)
    if answers is not None:
        await _check_scans(session, user, answers.scan_ids)
        inputs = answers.model_dump(mode="json")
        budget_cents = answers.budget_cents
    else:
        inputs, budget_cents = source.inputs, source.budget_cents

    plan = MealPlan(
        user_id=user.id,
        week_start=source.week_start,
        status=PlanStatus.PENDING,
        inputs={**inputs, "tz": tz},
        budget_cents=budget_cents,
        replan_of_id=source.id,
        created_at=now,
        notes=[],
    )
    return await _save_and_queue(session, user, queue, plan)


async def _save_and_queue(
    session: AsyncSession, user: User, queue: PlanJobQueue, plan: MealPlan
) -> MealPlan:
    repo = MealPlanRepository(session)
    await repo.add(plan)
    await session.commit()
    try:
        await queue.enqueue(plan.id)
    except Exception:
        logger.exception("couldn't queue plan %s", plan.id)
        plan.status = PlanStatus.FAILED
        plan.error = "Couldn't start making your plan. Try again."
        await session.commit()
    reloaded = await repo.get_for_user(plan.id, user.id)
    assert reloaded is not None
    return reloaded


async def get_plan(
    session: AsyncSession,
    user: User,
    plan_id: uuid.UUID,
    settings: Settings,
    now: datetime | None = None,
) -> MealPlan:
    await _fail_lost_plans(session, user, settings, now or datetime.now(UTC))
    plan = await MealPlanRepository(session).get_for_user(plan_id, user.id)
    if plan is None:
        raise PlanNotFoundError
    return plan


async def current_plan(
    session: AsyncSession, user: User, tz: str | None = None, now: datetime | None = None
) -> MealPlan:
    """The user's most recent ready plan, for the home screen.

    With `tz`, a plan whose meals are all in the past doesn't count, so home offers a new
    plan instead of last month's.
    """
    plans = await MealPlanRepository(session).ready_plans(user.id)
    if tz is None:
        if not plans:
            raise PlanNotFoundError
        return plans[0]
    today = local_today(tz, now or datetime.now(UTC))
    for plan in plans:
        last_day = max((m.date for m in plan.meals), default=plan.week_start + timedelta(days=6))
        if last_day >= today:
            return plan
    raise PlanNotFoundError


async def plan_defaults(session: AsyncSession, user: User) -> PlanInputs | None:
    """The A3 and A4 answers from the user's last plan, preferences and never-include included."""
    plan = await MealPlanRepository(session).latest_for_user(user.id)
    return None if plan is None else PlanInputs.model_validate(plan.inputs)


async def set_meal_locked(
    session: AsyncSession, user: User, plan_id: uuid.UUID, meal_id: uuid.UUID, locked: bool
) -> PlannedMeal:
    # Waits for a swap that's saving, which replaces the plan's meals (see plan_swap).
    await UserRepository(session).lock(user.id)
    if await MealPlanRepository(session).get_for_user(plan_id, user.id) is None:
        raise PlanNotFoundError
    meal = await PlannedMealRepository(session).get_in_plan(meal_id, plan_id)
    if meal is None:
        raise PlanNotFoundError
    meal.locked = locked
    await session.commit()
    return meal
