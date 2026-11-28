import uuid
from datetime import date
from typing import TYPE_CHECKING

from sqlalchemy import Boolean, Date, Float, ForeignKey, Integer, false
from sqlalchemy.orm import Mapped, mapped_column, relationship

from app.db import Base

if TYPE_CHECKING:
    from app.models.meal_plan import MealPlan
    from app.models.recipe import Recipe


class PlannedMeal(Base):
    """One meal on one day of a plan: Meal 1 to Meal N, no breakfast or snack names."""

    __tablename__ = "planned_meals"

    id: Mapped[uuid.UUID] = mapped_column(primary_key=True, default=uuid.uuid4)
    plan_id: Mapped[uuid.UUID] = mapped_column(
        ForeignKey("meal_plans.id", ondelete="CASCADE"), index=True
    )
    date: Mapped[date] = mapped_column(Date)
    meal_number: Mapped[int] = mapped_column(Integer)
    recipe_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("recipes.id", ondelete="CASCADE"))
    # Servings the user eats at this meal (0.5 to 2, set to hit their goals).
    portion: Mapped[float] = mapped_column(Float, default=1.0)
    locked: Mapped[bool] = mapped_column(Boolean, default=False)
    # Eaten 4 or more days after its cook day, so this portion goes in the freezer.
    freeze: Mapped[bool] = mapped_column(Boolean, default=False, server_default=false())

    plan: Mapped["MealPlan"] = relationship(back_populates="meals")
    recipe: Mapped["Recipe"] = relationship()
