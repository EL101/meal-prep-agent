import uuid
from datetime import date, datetime

from sqlalchemy import func, select, update
from sqlalchemy.orm import selectinload

from app.models.meal_plan import MealPlan, PlanStatus
from app.models.planned_meal import PlannedMeal
from app.repositories.base import BaseRepository

_WITH_CHILDREN = (
    selectinload(MealPlan.recipes),
    selectinload(MealPlan.meals),
    selectinload(MealPlan.grocery_items),
)


class MealPlanRepository(BaseRepository[MealPlan]):
    model = MealPlan

    async def get_for_user(self, plan_id: uuid.UUID, user_id: uuid.UUID) -> MealPlan | None:
        """A plan with its recipes, meals and groceries, or None if it isn't this user's."""
        result = await self.session.execute(
            select(MealPlan)
            .where(MealPlan.id == plan_id, MealPlan.user_id == user_id)
            .options(*_WITH_CHILDREN)
            .execution_options(populate_existing=True)
        )
        return result.scalar_one_or_none()

    async def get_with_children(self, plan_id: uuid.UUID) -> MealPlan | None:
        """Any user's plan with its children loaded, for the generation job."""
        result = await self.session.execute(
            select(MealPlan)
            .where(MealPlan.id == plan_id)
            .options(*_WITH_CHILDREN)
            .execution_options(populate_existing=True)
        )
        return result.scalar_one_or_none()

    async def fail_pending_created_before(
        self, user_id: uuid.UUID, cutoff: datetime, error: str
    ) -> int:
        """Mark the user's plans pending since before `cutoff` failed. Returns how many."""
        result = await self.session.execute(
            update(MealPlan)
            .where(
                MealPlan.user_id == user_id,
                MealPlan.status == PlanStatus.PENDING,
                MealPlan.created_at < cutoff,
            )
            .values(status=PlanStatus.FAILED, error=error)
        )
        return result.rowcount

    async def latest_for_user(
        self, user_id: uuid.UUID, *, status: PlanStatus | None = None, with_children: bool = False
    ) -> MealPlan | None:
        query = select(MealPlan).where(MealPlan.user_id == user_id)
        if status is not None:
            query = query.where(MealPlan.status == status)
        if with_children:
            query = query.options(*_WITH_CHILDREN)
        result = await self.session.execute(
            query.order_by(MealPlan.created_at.desc(), MealPlan.id.desc()).limit(1)
        )
        return result.scalar_one_or_none()

    async def pending_for_week(self, user_id: uuid.UUID, week_start: date) -> MealPlan | None:
        """The user's pending plan for the week starting `week_start`, if any."""
        result = await self.session.execute(
            select(MealPlan)
            .where(
                MealPlan.user_id == user_id,
                MealPlan.week_start == week_start,
                MealPlan.status == PlanStatus.PENDING,
            )
            .order_by(MealPlan.created_at.desc(), MealPlan.id.desc())
            .limit(1)
        )
        return result.scalar_one_or_none()

    async def ready_plans(self, user_id: uuid.UUID, limit: int = 10) -> list[MealPlan]:
        """The user's newest ready plans with their children, newest first."""
        result = await self.session.execute(
            select(MealPlan)
            .where(MealPlan.user_id == user_id, MealPlan.status == PlanStatus.READY)
            .options(*_WITH_CHILDREN)
            .order_by(MealPlan.created_at.desc(), MealPlan.id.desc())
            .limit(limit)
        )
        return list(result.scalars())

    async def count_for_week(self, user_id: uuid.UUID, week_start: date) -> int:
        """The user's plans for the week starting `week_start`, not counting failed ones."""
        result = await self.session.execute(
            select(func.count())
            .select_from(MealPlan)
            .where(
                MealPlan.user_id == user_id,
                MealPlan.week_start == week_start,
                MealPlan.status != PlanStatus.FAILED,
            )
        )
        return result.scalar_one()


class PlannedMealRepository(BaseRepository[PlannedMeal]):
    model = PlannedMeal

    async def get_in_plan(self, meal_id: uuid.UUID, plan_id: uuid.UUID) -> PlannedMeal | None:
        result = await self.session.execute(
            select(PlannedMeal).where(PlannedMeal.id == meal_id, PlannedMeal.plan_id == plan_id)
        )
        return result.scalar_one_or_none()
