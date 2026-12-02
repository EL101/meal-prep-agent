import uuid
from datetime import date

from sqlalchemy import select

from app.models.meal_plan import MealPlan, PlanStatus
from app.models.recipe import Recipe
from app.repositories.base import BaseRepository


class RecipeRepository(BaseRepository[Recipe]):
    model = Recipe

    async def past_for_user(
        self, user_id: uuid.UUID, exclude_plan_id: uuid.UUID, limit: int = 300
    ) -> list[tuple[Recipe, date]]:
        """The user's recipes from their other ready plans, with each plan's week, newest first.

        Only recipes saved with their draft, which a swap needs to price and check them.
        """
        result = await self.session.execute(
            select(Recipe, MealPlan.week_start)
            .join(MealPlan, Recipe.plan_id == MealPlan.id)
            .where(
                MealPlan.user_id == user_id,
                MealPlan.status == PlanStatus.READY,
                MealPlan.id != exclude_plan_id,
                Recipe.draft.is_not(None),
            )
            .order_by(MealPlan.created_at.desc(), MealPlan.id.desc(), Recipe.position)
            .limit(limit)
        )
        return [(recipe, week_start) for recipe, week_start in result.all()]

    async def past_one_for_user(
        self, recipe_id: uuid.UUID, user_id: uuid.UUID, exclude_plan_id: uuid.UUID
    ) -> Recipe | None:
        """One recipe from another of the user's ready plans, or None."""
        result = await self.session.execute(
            select(Recipe)
            .join(MealPlan, Recipe.plan_id == MealPlan.id)
            .where(
                Recipe.id == recipe_id,
                MealPlan.user_id == user_id,
                MealPlan.status == PlanStatus.READY,
                MealPlan.id != exclude_plan_id,
                Recipe.draft.is_not(None),
            )
        )
        return result.scalar_one_or_none()
