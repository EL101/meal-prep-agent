"""Checks every drafted recipe must pass. Pure functions, so each rule has a unit test."""

import re
import unicodedata

from app.schemas.plan import Equipment
from app.services.recipe_ai import DraftRecipe

# Used when the user picks no equipment on A4.
DEFAULT_EQUIPMENT = (Equipment.STOVETOP, Equipment.OVEN, Equipment.MICROWAVE)

# Assumed on hand unless the preferences say otherwise, so they cost $0.
STAPLE_TERMS = ("salt", "pepper", "black pepper", "oil", "olive oil", "vegetable oil")
_STAPLE_EXCEPTIONS = ("bell pepper", "chili pepper", "jalapeno pepper", "sesame oil")


def _singular(word: str) -> str:
    if len(word) > 3 and word.endswith(("ches", "shes", "sses", "xes", "oes")):
        return word[:-2]
    if len(word) > 3 and word.endswith("ies"):
        return word[:-3] + "y"
    if len(word) > 3 and word.endswith("s") and not word.endswith("ss"):
        return word[:-1]
    return word


# Scripts written without spaces between words. Each character is its own token there, so
# "味噌" still matches inside "味噌汁".
_UNSPACED = "\u3040-\u30ff\u3400-\u4dbf\u4e00-\u9fff\uf900-\ufaff"
_TOKEN = re.compile(f"[{_UNSPACED}]|[^\\W\\d_{_UNSPACED}]+")


def words(text: str) -> list[str]:
    """Lower-case, singular words in any script, with accents and punctuation dropped.

    "Jalapeño" and "jalapeno" give the same word. Both sides of a match go through this, so
    dropping marks can only make a never-include term match more, never less.
    """
    decomposed = unicodedata.normalize("NFKD", text.casefold())
    plain = "".join(c for c in decomposed if not unicodedata.combining(c))
    return [_singular(w) for w in _TOKEN.findall(plain)]


def _contains(haystack: list[str], needle: list[str]) -> bool:
    n = len(needle)
    return n > 0 and any(haystack[i : i + n] == needle for i in range(len(haystack) - n + 1))


def restricted_hits(recipe: DraftRecipe, terms: list[str]) -> list[str]:
    """Never-include terms that appear in the recipe's name, ingredients or steps.

    Matching is by whole words, singular and plural alike, so "peanut" catches
    "Peanut butter" and "peanuts" but "pea" doesn't catch "peanut".
    """
    texts = [recipe.name, *(i.name for i in recipe.ingredients), *recipe.steps]
    text_words = [words(t) for t in texts]
    return [term for term in terms if any(_contains(tw, words(term)) for tw in text_words)]


def is_staple(name: str) -> bool:
    w = words(name)
    if any(_contains(w, words(e)) for e in _STAPLE_EXCEPTIONS):
        return False
    return w in [words(s) for s in STAPLE_TERMS]


def recipe_problems(
    recipe: DraftRecipe,
    *,
    equipment: list[Equipment],
    restricted_terms: list[str],
    needs_freezing: bool,
) -> list[str]:
    """Why this recipe can't be used, or [] if it passes."""
    problems = []
    hits = restricted_hits(recipe, restricted_terms)
    if hits:
        problems.append(f"{recipe.name} uses never-include items ({', '.join(hits)})")
    allowed = set(equipment or DEFAULT_EQUIPMENT)
    extra = [e for e in recipe.equipment if e not in allowed]
    if extra:
        problems.append(f"{recipe.name} needs equipment the user doesn't have ({', '.join(extra)})")
    if needs_freezing and not recipe.freezer_friendly:
        problems.append(f"{recipe.name} must freeze well, since its batch covers over 4 days")
    if not recipe.ingredients:
        problems.append(f"{recipe.name} has no ingredients")
    if any(i.grams_per_serving <= 0 for i in recipe.ingredients):
        problems.append(f"{recipe.name} has an ingredient with no weight")
    if recipe.active_minutes <= 0:
        problems.append(f"{recipe.name} has no hands-on time")
    return problems


def fit_session_time(
    recipes: list[DraftRecipe], session_minutes: int
) -> tuple[list[DraftRecipe], list[DraftRecipe]]:
    """Keep a session's recipes within its hands-on minutes, dropping the longest first.

    Returns (kept, dropped), each in the original order. Kept may be empty when even the
    shortest recipe takes too long.
    """
    by_length = sorted(range(len(recipes)), key=lambda i: recipes[i].active_minutes)
    total = sum(r.active_minutes for r in recipes)
    dropped_ids: set[int] = set()
    while by_length and total > session_minutes:
        i = by_length.pop()
        dropped_ids.add(i)
        total -= recipes[i].active_minutes
    kept = [r for i, r in enumerate(recipes) if i not in dropped_ids]
    dropped = [r for i, r in enumerate(recipes) if i in dropped_ids]
    return kept, dropped
