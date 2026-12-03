import uuid
from enum import StrEnum
from typing import TYPE_CHECKING

from sqlalchemy import Boolean, Float, ForeignKey, Integer, String
from sqlalchemy.orm import Mapped, mapped_column, relationship

from app.db import Base

if TYPE_CHECKING:
    from app.models.meal_plan import MealPlan


class GroceryCategory(StrEnum):
    """The section headers on the grocery list."""

    PRODUCE = "produce"
    MEAT = "meat"
    DAIRY_AND_EGGS = "dairy_and_eggs"
    PANTRY_AND_FROZEN = "pantry_and_frozen"


class PriceSource(StrEnum):
    RECEIPT = "receipt"
    KROGER = "kroger"
    BLS = "bls"
    # Claude's estimate, for items with no receipt, Kroger or BLS price.
    ESTIMATE = "estimate"
    # Items assumed on hand or already in the kitchen, at $0.
    IN_KITCHEN = "in_kitchen"


class GroceryItem(Base):
    """One line on a plan's grocery list."""

    __tablename__ = "grocery_items"

    id: Mapped[uuid.UUID] = mapped_column(primary_key=True, default=uuid.uuid4)
    plan_id: Mapped[uuid.UUID] = mapped_column(
        ForeignKey("meal_plans.id", ondelete="CASCADE"), index=True
    )
    name: Mapped[str] = mapped_column(String(200))
    category: Mapped[str] = mapped_column(String(32))
    quantity: Mapped[float] = mapped_column(Float)
    unit: Mapped[str] = mapped_column(String(32))
    # Whole packages bought, in cents. 0 for items already in the kitchen.
    price_cents: Mapped[int] = mapped_column(Integer)
    price_source: Mapped[str] = mapped_column(String(16))
    in_kitchen: Mapped[bool] = mapped_column(Boolean, default=False)
    # Items already in the kitchen: quantity stays in grams (unit "g"), and the app shows it as
    # quantity / display_grams_per_unit in this unit ("6 eggs", "2 tbsp"). "" means a count with
    # no unit. Null on lines bought by the package and on plans made before display units.
    display_unit: Mapped[str | None] = mapped_column(String(32), nullable=True)
    display_grams_per_unit: Mapped[float | None] = mapped_column(Float, nullable=True)

    plan: Mapped["MealPlan"] = relationship(back_populates="grocery_items")
