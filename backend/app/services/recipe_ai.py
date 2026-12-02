"""The Claude calls in plan generation: reading the request, and drafting recipes.

Claude picks dishes people want to eat. It never decides the numbers that matter: code checks
every recipe it writes against never-include, equipment and time, and the solver sets portions
and prices under the budget cap.
"""

import json
import logging
from dataclasses import dataclass, field
from datetime import date
from typing import Protocol

import anthropic
from pydantic import BaseModel, ConfigDict, Field
from pydantic.json_schema import SkipJsonSchema

from app.models.grocery_item import GroceryCategory
from app.schemas.plan import Equipment

logger = logging.getLogger(__name__)


class PlanGenerationError(Exception):
    """A plan job can't finish. The message is shown to the user on the failed plan."""


# Structured outputs. No numeric constraints here (the API doesn't enforce them); code
# validates the values instead.


class InventoryWeight(BaseModel):
    name: str = Field(description="The kitchen item's name, exactly as given")
    grams: float = Field(description="Estimated total weight on hand, in grams")
    # The amount the user confirmed on A2 ("6", "5 lb"), filled in by code, not Claude, so the
    # grocery list can show what's used from the kitchen in the user's own unit.
    quantity: SkipJsonSchema[float | None] = None
    unit: SkipJsonSchema[str | None] = None


class RequestAnalysis(BaseModel):
    restricted_terms: list[str] = Field(
        description=(
            "Every never-include tag as given, plus each specific ingredient it covers, in "
            "lower case. 'peanuts' becomes peanuts, peanut butter, peanut oil, satay sauce."
        )
    )
    dish_count: int | None = Field(
        description="Unique dishes for the week if the preferences set one, else null"
    )
    staples_on_hand: bool = Field(
        description="False only if the preferences say salt, pepper or oil must be bought"
    )
    taste_notes: str = Field(description="The preferences that are about taste, in one line")
    inventory: list[InventoryWeight]


def _require_all(schema: dict) -> None:
    schema["required"] = list(schema.get("properties", {}))


class DraftIngredient(BaseModel):
    # Claude must fill every field. The defaults are only for drafts saved before a field
    # existed, which re-plans and swaps load again.
    model_config = ConfigDict(json_schema_extra=_require_all)

    name: str = Field(description="Plain ingredient name, e.g. 'chicken thighs'")
    grams_per_serving: float = Field(description="Raw weight in one serving, in grams")
    unit: str = Field(
        default="g",
        description=(
            "The everyday unit a home cook measures this in, singular: a count for whole "
            "items ('egg', 'clove', 'onion', 'tortilla', 'can'), 'cup', 'tbsp' or 'tsp' for "
            "grains, liquids, sauces and spices, 'lb' or 'oz' for meat, fish and cheese. 'g' "
            "only when nothing else fits."
        ),
    )
    grams_per_unit: float = Field(
        default=1.0,
        description=(
            "Grams in ONE of that unit, e.g. egg 50, garlic clove 5, cup of dry rice 185, "
            "tbsp olive oil 14, lb 454, oz 28"
        ),
    )
    category: GroceryCategory
    price_key: str | None = Field(
        description="The matching key from the BLS price list, or null if none matches"
    )
    inventory_name: str | None = Field(
        description="The kitchen item's exact name if this uses it, else null"
    )
    est_kcal_per_100g: float
    est_protein_g_per_100g: float
    est_package_grams: float = Field(description="Smallest common store package, in grams")
    est_package_price_cents: int = Field(description="That package's typical US price")
    est_package_label: str = Field(description="e.g. '1 lb', '15 oz can', 'bunch'")


class DraftRecipe(BaseModel):
    name: str
    cook_day: date = Field(description="One of the cook days given")
    active_minutes: int = Field(description="Hands-on minutes for the whole batch")
    equipment: list[Equipment]
    freezer_friendly: bool
    ingredients: list[DraftIngredient] = Field(description="For ONE serving")
    steps: list[str]


class DraftRecipes(BaseModel):
    recipes: list[DraftRecipe]


@dataclass(frozen=True)
class CookSessionBrief:
    cook_day: date
    days: tuple[date, ...]
    dishes: int
    meals: int
    needs_freezing: bool


@dataclass(frozen=True)
class RecipeBrief:
    """Everything Claude needs to draft one week's recipes."""

    sessions: list[CookSessionBrief]
    session_minutes: int
    equipment: list[Equipment]
    restricted_terms: list[str]
    taste_notes: str
    budget_cents: int
    daily_kcal: int
    daily_protein_g: int
    meals_per_day: int
    inventory: list[str]
    bls_catalog: list[str]
    # False when the preferences say salt, pepper and oil must be bought too.
    staples_on_hand: bool = True
    # Why earlier drafts were sent back, newest last.
    feedback: list[str] = field(default_factory=list)
    # Dishes kept from locked meals on a re-plan. Claude writes only the others.
    kept_dishes: list[str] = field(default_factory=list)


class RecipeDrafter(Protocol):
    input_tokens: int
    output_tokens: int

    async def analyze(
        self, restricted: list[str], preferences: str, inventory: list[dict]
    ) -> RequestAnalysis: ...

    async def draft(self, brief: RecipeBrief) -> list[DraftRecipe]: ...


_ANALYZE_SYSTEM = """You prepare inputs for a weekly meal-prep planner. Read the user's \
never-include list, free-text preferences and kitchen items, and return structured data.

- restricted_terms: keep every tag, then add the specific ingredients, products and sauces \
each one covers, so a plain text match catches them. Be thorough: these are often allergies.
- dish_count: only when the preferences state a number of unique dishes or recipes.
- inventory: estimate the weight in grams of each kitchen item (6 eggs is about 300 g)."""

_DRAFT_SYSTEM = """You write recipes for a one-person weekly meal-prep plan. Code checks \
everything you write and a solver sets portions and the shopping list, so follow the rules \
exactly and give honest estimates.

Rules:
- Write exactly the number of dishes asked for on each cook day, with that cook_day.
- Never use a never-include ingredient, in any form, in the ingredients or the steps.
- Use only the listed equipment.
- Each cook day's dishes together must fit in the session's hands-on minutes. Oven, slow \
cooker or rice cooker time can overlap, so count only hands-on time.
- When a cook day covers more than 4 days, every dish that day must freeze and reheat well.
- Ingredients are for ONE serving, in raw grams. Also give each one the unit a cook would \
measure it in and the grams in one of that unit (eggs by the egg, rice by the cup, oil by the \
tbsp, chicken by the lb), so amounts read naturally: never weigh eggs or garlic in grams.
- Set price_key when an ingredient is one of the BLS price list items, and inventory_name \
when it uses something already in the kitchen. Use kitchen items first.
- Favor cheap, filling, protein-dense staples: the whole week must cost well under the budget."""


def _brief_prompt(brief: RecipeBrief) -> str:
    sessions = [
        {
            "cook_day": s.cook_day.isoformat(),
            "weekday": s.cook_day.strftime("%A"),
            "dishes": s.dishes,
            "covers_days": len(s.days),
            "meals_covered": s.meals,
            "must_freeze_well": s.needs_freezing,
        }
        for s in brief.sessions
    ]
    lines = [
        f"Cook sessions: {json.dumps(sessions)}",
        f"Hands-on minutes per session: {brief.session_minutes}",
        f"Equipment: {', '.join(brief.equipment)}",
        f"Never include: {', '.join(brief.restricted_terms) or 'nothing'}",
        f"Taste preferences: {brief.taste_notes or 'none'}",
        f"Weekly grocery budget: ${brief.budget_cents / 100:.2f}",
        (
            f"Daily goals: {brief.daily_kcal} kcal and {brief.daily_protein_g} g protein, "
            f"over {brief.meals_per_day} meals a day"
        ),
        f"Already in the kitchen: {', '.join(brief.inventory) or 'nothing'}",
        (
            "Salt, pepper and cooking oil are on hand and can be left out of the ingredients."
            if brief.staples_on_hand
            else "Salt, pepper and cooking oil are NOT on hand: list every one a recipe uses, "
            "with its weight, so it goes on the shopping list."
        ),
        "BLS price list (key: name):\n" + "\n".join(brief.bls_catalog),
    ]
    if brief.kept_dishes:
        lines.append(
            "These dishes are already in the plan and stay as they are. Don't write them "
            "again, and pick different dishes so the week has variety: "
            + ", ".join(brief.kept_dishes)
        )
    if brief.feedback:
        lines.append(
            "Earlier drafts were sent back. Fix these:\n"
            + "\n".join(f"- {f}" for f in brief.feedback)
        )
    return "\n\n".join(lines)


class ClaudeRecipeDrafter:
    def __init__(
        self,
        api_key: str,
        model: str,
        client: anthropic.AsyncAnthropic | None = None,
        fast_model: str | None = None,
    ):
        if not api_key and client is None:
            raise PlanGenerationError("Plan generation isn't set up yet (no Anthropic key).")
        self._client = client or anthropic.AsyncAnthropic(api_key=api_key)
        self._model = model
        # Reading the request is lookup work; the main model writes the recipes.
        self._fast_model = fast_model or model
        self.input_tokens = 0
        self.output_tokens = 0

    async def _parse[T: BaseModel](
        self, system: str, prompt: str, output: type[T], *, fast: bool = False
    ) -> T:
        model = self._fast_model if fast else self._model
        # On a policy decline, the API retries the request on a fallback model. Haiku has no
        # server-side fallback.
        fallback = (
            {}
            if model.startswith("claude-haiku")
            else {"betas": ["server-side-fallback-2026-07-01"], "fallbacks": "default"}
        )
        try:
            response = await self._client.beta.messages.parse(
                model=model,
                max_tokens=16000,
                system=system,
                messages=[{"role": "user", "content": prompt}],
                output_format=output,
                thinking={"type": "adaptive"},
                output_config={"effort": "medium"},
                **fallback,
            )
        except anthropic.APIError as e:
            logger.exception("Claude call failed")
            raise PlanGenerationError("Couldn't reach the recipe writer. Try again.") from e
        self.input_tokens += response.usage.input_tokens
        self.output_tokens += response.usage.output_tokens
        if response.stop_reason == "refusal" or response.parsed_output is None:
            logger.error("Claude returned no usable output: %s", response.stop_reason)
            raise PlanGenerationError("The recipe writer couldn't write this plan.")
        return response.parsed_output

    async def analyze(
        self, restricted: list[str], preferences: str, inventory: list[dict]
    ) -> RequestAnalysis:
        prompt = (
            f"Never include: {json.dumps(restricted)}\n"
            f"Preferences: {json.dumps(preferences)}\n"
            f"Kitchen items: {json.dumps(inventory)}"
        )
        return await self._parse(_ANALYZE_SYSTEM, prompt, RequestAnalysis, fast=True)

    async def draft(self, brief: RecipeBrief) -> list[DraftRecipe]:
        result = await self._parse(_DRAFT_SYSTEM, _brief_prompt(brief), DraftRecipes)
        return result.recipes
