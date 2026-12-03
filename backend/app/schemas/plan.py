"""Request and response models for meal plans (flow A)."""

import uuid
from datetime import date, datetime
from enum import StrEnum
from typing import Annotated
from zoneinfo import ZoneInfo, ZoneInfoNotFoundError

from pydantic import (
    AfterValidator,
    BaseModel,
    ConfigDict,
    Field,
    StringConstraints,
    field_validator,
)


class Weekday(StrEnum):
    SUN = "sun"
    MON = "mon"
    TUE = "tue"
    WED = "wed"
    THU = "thu"
    FRI = "fri"
    SAT = "sat"


class Equipment(StrEnum):
    OVEN = "oven"
    STOVETOP = "stovetop"
    MICROWAVE = "microwave"
    RICE_COOKER = "rice_cooker"
    AIR_FRYER = "air_fryer"
    SLOW_COOKER = "slow_cooker"
    BLENDER = "blender"


def validate_time_zone(value: str) -> str:
    try:
        ZoneInfo(value)
    except (ZoneInfoNotFoundError, ValueError):
        raise ValueError("unknown time zone") from None
    return value


TimeZone = Annotated[str, AfterValidator(validate_time_zone)]

ShortText = Annotated[str, StringConstraints(strip_whitespace=True, min_length=1, max_length=100)]


class Store(BaseModel):
    name: ShortText
    # Set for Kroger stores, so prices can come from the Kroger API.
    kroger_location_id: str | None = Field(default=None, max_length=32)


class InventoryItem(BaseModel):
    """Something already in the kitchen, confirmed on A2."""

    name: ShortText
    quantity: float | None = Field(default=None, gt=0)
    unit: str | None = Field(default=None, max_length=32)


class PlanInputs(BaseModel):
    """The A3 and A4 answers. These are what the next plan prefills from."""

    budget_cents: int = Field(ge=1_000, le=50_000)
    store: Store
    daily_kcal: int = Field(ge=1_000, le=5_000)
    daily_protein_g: int = Field(ge=0, le=400)
    cook_days: list[Weekday] = Field(min_length=1, max_length=7)
    meals_per_day: int = Field(ge=1, le=6)
    session_minutes: int = Field(ge=15, le=180, multiple_of=15)
    equipment: list[Equipment] = Field(default_factory=list)
    preferences: str = Field(default="", max_length=500)
    restricted_ingredients: list[str] = Field(default_factory=list, max_length=50)

    @field_validator("cook_days", "equipment")
    @classmethod
    def no_duplicates(cls, values: list) -> list:
        if len(set(values)) != len(values):
            raise ValueError("must not repeat a value")
        return values

    @field_validator("preferences")
    @classmethod
    def strip_preferences(cls, value: str) -> str:
        return value.strip()

    @field_validator("restricted_ingredients")
    @classmethod
    def normalize_restricted(cls, values: list[str]) -> list[str]:
        """Trim, lower-case and de-duplicate the never-include tags, keeping their order."""
        seen: dict[str, None] = {}
        for value in values:
            tag = " ".join(value.split()).lower()
            if len(tag) > 60:
                raise ValueError("each item must be at most 60 characters")
            if tag:
                seen.setdefault(tag, None)
        return list(seen)


class PlanAnswers(PlanInputs):
    """Every answer from A1 to A4: what a plan was made from, and what a re-plan starts from."""

    # What's already in the kitchen: the items the user confirmed on A2.
    inventory: list[InventoryItem] = Field(default_factory=list, max_length=200)
    # The A1 scans those items came from, so the plan can use their receipt prices.
    scan_ids: list[uuid.UUID] = Field(default_factory=list, max_length=5)


class PlanRequest(PlanAnswers):
    # The user's IANA time zone, e.g. "America/New_York". Sets which week the plan is for.
    tz: TimeZone


class RecipeRead(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: uuid.UUID
    name: str
    cook_day: date
    batch_servings: float
    kcal_per_serving: int
    protein_g_per_serving: int
    active_minutes: int
    needs_freezing: bool
    ingredients: list[dict]
    steps: list[str]


class PlannedMealRead(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: uuid.UUID
    date: date
    meal_number: int
    recipe_id: uuid.UUID
    portion: float
    locked: bool
    freeze: bool


class GroceryItemRead(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: uuid.UUID
    name: str
    category: str
    quantity: float
    unit: str
    price_cents: int
    price_source: str
    in_kitchen: bool
    display_unit: str | None = None
    display_grams_per_unit: float | None = None


class PlanRead(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: uuid.UUID
    status: str
    week_start: date
    budget_cents: int
    est_total_cents: int | None
    avg_kcal: int | None
    avg_protein_g: int | None
    error: str | None
    notes: list[str]
    created_at: datetime
    # The store the grocery prices are for.
    store_name: str | None
    # The plan this one re-planned, if any.
    replan_of_id: uuid.UUID | None
    # The answers it was made from, so Re-plan can open the flow with them filled in.
    inputs: PlanAnswers
    recipes: list[RecipeRead]
    meals: list[PlannedMealRead]
    grocery_items: list[GroceryItemRead]


class PlanDefaults(BaseModel):
    """Prefill for A3 and A4. `inputs` is None until the user's first plan."""

    inputs: PlanInputs | None


class ReplanRequest(BaseModel):
    tz: TimeZone
    # The answers as edited in the flow. Without them, the re-plan reuses the plan's own.
    answers: PlanAnswers | None = None


class MealLockUpdate(BaseModel):
    locked: bool


class PastRecipeRead(BaseModel):
    """A recipe offered as a swap for a meal: another dish of this plan, or one from an
    earlier plan."""

    id: uuid.UUID
    name: str
    kcal_per_serving: int
    protein_g_per_serving: int
    active_minutes: int
    # The week of the plan it was last in.
    week_start: date
    # One of this plan's own dishes, listed first.
    in_this_plan: bool
    # Why it can't replace this meal (never-include, equipment, freezing, cook time), or []
    # when it can. Going over budget doesn't block a swap.
    problems: list[str]


class MealSwapRequest(BaseModel):
    # A recipe id from `GET /plans/{id}/meals/{meal_id}/past-recipes`.
    recipe_id: uuid.UUID


class QuotaRead(BaseModel):
    used: int
    # None means no limit.
    limit: int | None
    remaining: int | None
    resets_at: datetime
