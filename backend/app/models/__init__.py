"""SQLAlchemy ORM models (database tables), one module per table.

Import each model here so Alembic autogenerate can find it through Base.metadata.
"""

from app.db import Base
from app.models.grocery_item import GroceryItem
from app.models.grocery_price import GroceryPrice
from app.models.inventory_scan import InventoryScan
from app.models.meal_plan import MealPlan
from app.models.planned_meal import PlannedMeal
from app.models.receipt_price import SavedReceiptPrice
from app.models.recipe import Recipe
from app.models.user import User

__all__ = [
    "Base",
    "GroceryItem",
    "GroceryPrice",
    "InventoryScan",
    "MealPlan",
    "PlannedMeal",
    "Recipe",
    "SavedReceiptPrice",
    "User",
]
