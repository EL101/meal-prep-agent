import uuid
from datetime import date
from typing import TYPE_CHECKING, Any

from sqlalchemy import JSON, Boolean, Date, Float, ForeignKey, Integer, String
from sqlalchemy.orm import Mapped, mapped_column, relationship

from app.db import Base

if TYPE_CHECKING:
    from app.models.meal_plan import MealPlan


class Recipe(Base):
    """One unique dish in a plan, cooked once on its cook day."""

    __tablename__ = "recipes"

    id: Mapped[uuid.UUID] = mapped_column(primary_key=True, default=uuid.uuid4)
    plan_id: Mapped[uuid.UUID] = mapped_column(
        ForeignKey("meal_plans.id", ondelete="CASCADE"), index=True
    )
    # Display order within the plan.
    position: Mapped[int] = mapped_column(Integer, default=0)
    name: Mapped[str] = mapped_column(String(200))
    cook_day: Mapped[date] = mapped_column(Date)
    batch_servings: Mapped[float] = mapped_column(Float)
    kcal_per_serving: Mapped[int] = mapped_column(Integer)
    protein_g_per_serving: Mapped[int] = mapped_column(Integer)
    active_minutes: Mapped[int] = mapped_column(Integer)
    # The batch covers more days than food keeps in the fridge, so freeze some portions.
    needs_freezing: Mapped[bool] = mapped_column(Boolean, default=False)
    # [{"name": ..., "quantity": ..., "unit": ...}]
    ingredients: Mapped[list[dict[str, Any]]] = mapped_column(JSON, default=list)
    steps: Mapped[list[str]] = mapped_column(JSON, default=list)
    # The recipe as Claude drafted it (a DraftRecipe), so a re-plan can keep it when one of
    # its meals is locked. None on plans made before re-plans existed.
    draft: Mapped[dict[str, Any] | None] = mapped_column(JSON)

    plan: Mapped["MealPlan"] = relationship(back_populates="recipes")
