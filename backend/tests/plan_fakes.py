"""Stand-ins for Claude and USDA in plan generation tests."""

from collections.abc import Callable

from app.models.grocery_item import GroceryCategory
from app.schemas.plan import Equipment
from app.services.nutrition import Nutrients, NutritionLookup
from app.services.recipe_ai import (
    DraftIngredient,
    DraftRecipe,
    InventoryWeight,
    RecipeBrief,
    RequestAnalysis,
)


def ingredient(name: str, grams: float, **overrides) -> DraftIngredient:
    """A per-serving ingredient with plausible estimates (chicken-like by default)."""
    fields = {
        "name": name,
        "grams_per_serving": grams,
        "category": GroceryCategory.PANTRY_AND_FROZEN,
        "price_key": None,
        "inventory_name": None,
        "est_kcal_per_100g": 100.0,
        "est_protein_g_per_100g": 5.0,
        "est_package_grams": 450.0,
        "est_package_price_cents": 250,
        "est_package_label": "1 lb",
    }
    return DraftIngredient(**(fields | overrides))


def bowl(name: str, cook_day, **overrides) -> DraftRecipe:
    """About 720 kcal and 55 g protein a serving, roughly $2.20 a serving."""
    fields = {
        "name": name,
        "cook_day": cook_day,
        "active_minutes": 30,
        "equipment": [Equipment.STOVETOP],
        "freezer_friendly": True,
        "ingredients": [
            ingredient(
                "chicken breast",
                150,
                category=GroceryCategory.MEAT,
                price_key="chicken_breast",
                unit="lb",
                grams_per_unit=454,
                est_kcal_per_100g=165,
                est_protein_g_per_100g=31,
            ),
            ingredient(
                "white rice",
                100,
                price_key="white_rice",
                unit="cup",
                grams_per_unit=185,
                est_kcal_per_100g=360,
                est_protein_g_per_100g=7,
            ),
            ingredient(
                "broccoli",
                80,
                category=GroceryCategory.PRODUCE,
                est_kcal_per_100g=34,
                est_protein_g_per_100g=2.8,
                est_package_grams=400,
                est_package_price_cents=250,
                est_package_label="crown",
            ),
            ingredient(
                "olive oil",
                10,
                unit="tbsp",
                grams_per_unit=14,
                est_kcal_per_100g=884,
                est_protein_g_per_100g=0,
            ),
        ],
        "steps": ["Cook the rice.", "Sear the chicken.", "Steam the broccoli."],
    }
    return DraftRecipe(**(fields | overrides))


def bowls_for(brief: RecipeBrief) -> list[DraftRecipe]:
    """The dishes each cook session asks for, all bowls."""
    return [
        bowl(f"Bowl {s.cook_day:%a} {i + 1}", s.cook_day)
        for s in brief.sessions
        for i in range(s.dishes)
    ]


class FakeDrafter:
    """Answers `draft` with each callable in `drafts` in turn (the last one repeats)."""

    def __init__(
        self,
        drafts: list[Callable[[RecipeBrief], list[DraftRecipe]]] | None = None,
        analysis: RequestAnalysis | None = None,
    ) -> None:
        self.drafts = drafts or [bowls_for]
        self.analysis = analysis
        self.briefs: list[RecipeBrief] = []
        self.input_tokens = 0
        self.output_tokens = 0

    async def analyze(self, restricted, preferences, inventory) -> RequestAnalysis:
        self.input_tokens += 100
        self.output_tokens += 50
        if self.analysis is not None:
            return self.analysis
        return RequestAnalysis(
            restricted_terms=[*restricted, *(f"{t} butter" for t in restricted)],
            dish_count=None,
            staples_on_hand=True,
            taste_notes=preferences,
            inventory=[
                InventoryWeight(name=i["name"], grams=50 * i.get("quantity", 1)) for i in inventory
            ],
        )

    async def draft(self, brief: RecipeBrief) -> list[DraftRecipe]:
        self.input_tokens += 1000
        self.output_tokens += 2000
        self.briefs.append(brief)
        make = self.drafts[min(len(self.briefs) - 1, len(self.drafts) - 1)]
        return make(brief)


class FakeNutrition:
    def __init__(self, table: dict[str, Nutrients] | None = None, portions=None) -> None:
        self.table = table or {}
        self.portions = portions or {}
        self.lookups: list[str] = []
        self.timeouts: list[float] = []

    async def lookup_many(self, names, timeout) -> NutritionLookup:
        self.lookups.extend(names)
        self.timeouts.append(timeout)
        return NutritionLookup(
            {n: self.table.get(n) for n in names},
            portions={n: self.portions[n] for n in names if n in self.portions},
        )
