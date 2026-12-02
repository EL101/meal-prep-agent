import uuid
from datetime import UTC, date, datetime
from enum import StrEnum
from typing import TYPE_CHECKING, Any

from sqlalchemy import JSON, Date, DateTime, ForeignKey, Integer, String, Text, func
from sqlalchemy.orm import Mapped, mapped_column, relationship

from app.db import Base

if TYPE_CHECKING:
    from app.models.grocery_item import GroceryItem
    from app.models.planned_meal import PlannedMeal
    from app.models.recipe import Recipe


class PlanStatus(StrEnum):
    PENDING = "pending"
    READY = "ready"
    FAILED = "failed"


class MealPlan(Base):
    """One generated week of meals for one user."""

    __tablename__ = "meal_plans"

    id: Mapped[uuid.UUID] = mapped_column(primary_key=True, default=uuid.uuid4)
    user_id: Mapped[uuid.UUID] = mapped_column(
        ForeignKey("users.id", ondelete="CASCADE"), index=True
    )
    # The Sunday the planned week starts on.
    week_start: Mapped[date] = mapped_column(Date)
    status: Mapped[str] = mapped_column(String(16), default=PlanStatus.PENDING)
    # Snapshot of the request that made this plan. The next plan's defaults come from here,
    # preferences and never-include included.
    inputs: Mapped[dict[str, Any]] = mapped_column(JSON)
    budget_cents: Mapped[int] = mapped_column(Integer)
    est_total_cents: Mapped[int | None] = mapped_column(Integer)
    avg_kcal: Mapped[int | None] = mapped_column(Integer)
    avg_protein_g: Mapped[int | None] = mapped_column(Integer)
    replan_of_id: Mapped[uuid.UUID | None] = mapped_column(
        ForeignKey("meal_plans.id", ondelete="SET NULL")
    )
    error: Mapped[str | None] = mapped_column(Text)
    # What Claude read from the request (a RequestAnalysis): never-include tags expanded into
    # the ingredients they cover, whether staples are on hand, and kitchen item weights. Kept
    # so a swap can check and price a dish without asking Claude again. None on older plans.
    analysis: Mapped[dict[str, Any] | None] = mapped_column(JSON)
    # Shown with a ready plan, e.g. a goal the budget couldn't reach.
    notes: Mapped[list[str]] = mapped_column(JSON, default=list, server_default="[]")
    # Claude usage for the generation job, summed over every call and retry.
    claude_input_tokens: Mapped[int | None] = mapped_column(Integer)
    claude_output_tokens: Mapped[int | None] = mapped_column(Integer)
    # Set in Python (UTC) as well as by the database, so quota queries compare like with like.
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True),
        default=lambda: datetime.now(UTC),
        server_default=func.now(),
        index=True,
    )

    @property
    def store_name(self) -> str | None:
        """The store the prices are for, from the request (A6's header)."""
        store = (self.inputs or {}).get("store") or {}
        return store.get("name")

    recipes: Mapped[list["Recipe"]] = relationship(
        back_populates="plan", cascade="all, delete-orphan", order_by="Recipe.position"
    )
    meals: Mapped[list["PlannedMeal"]] = relationship(
        back_populates="plan",
        cascade="all, delete-orphan",
        order_by="(PlannedMeal.date, PlannedMeal.meal_number)",
    )
    grocery_items: Mapped[list["GroceryItem"]] = relationship(
        back_populates="plan",
        cascade="all, delete-orphan",
        order_by="(GroceryItem.category, GroceryItem.name)",
    )
