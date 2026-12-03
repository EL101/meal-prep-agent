"""Grams in a household measure ("1 cup", "1 tbsp", "1 large egg"), from USDA FoodData Central.

Claude gives each ingredient an everyday unit and its estimate of the grams in one. When the
ingredient's USDA entry lists that measure, USDA's weight replaces the estimate. The estimate
stays when USDA has no such measure, or when USDA's value is far from it (likely another form
of the food, such as cooked instead of dry).
"""

import logging
import math
import re
from collections.abc import Sequence
from dataclasses import dataclass

logger = logging.getLogger(__name__)

# Volumes in teaspoons, so one USDA volume measure covers the others ("cup" gives "tbsp").
VOLUME_TSP = {
    "tsp": 1,
    "tbsp": 3,
    "fl oz": 6,
    "cup": 48,
    "pint": 96,
    "quart": 192,
    "ml": 1 / 4.92892,
    "l": 1000 / 4.92892,
}
# Units with a fixed weight never use USDA.
MASS = {"g", "kg", "oz", "lb", "mg"}

_ALIASES = {
    "teaspoon": "tsp",
    "t": "tsp",
    "tablespoon": "tbsp",
    "tbs": "tbsp",
    "tbl": "tbsp",
    "c": "cup",
    "fluid ounce": "fl oz",
    "ounce": "oz",
    "pound": "lb",
    "lbs": "lb",
    "gram": "g",
    "milliliter": "ml",
    "millilitre": "ml",
    "liter": "l",
    "litre": "l",
    "pt": "pint",
    "qt": "quart",
}
# Size words USDA uses for one whole item ("1 large", "1 medium"). A count unit that names
# the food itself ("egg" for eggs, "onion" for onions) matches these.
_SIZES = {"large", "medium", "small", "extra", "jumbo", "whole", "each", "item", "fruit", "piece"}
# Serving sizes USDA lists beside the measures ("RACC", "NLEA serving"). Not a measure.
_SERVINGS = {"racc", "nlea"}
# USDA's value is used only within this factor of Claude's estimate.
MAX_RATIO = 3.0


@dataclass(frozen=True)
class Portion:
    """One household measure: one `unit` ("cup", "tbsp", "large") weighs `grams`."""

    unit: str
    text: str
    grams: float


def unit_key(unit: str) -> str:
    """'Tablespoons' -> 'tbsp', 'cloves' -> 'clove', 'fl. oz' -> 'fl oz'."""
    text = " ".join(unit.lower().replace(".", " ").split())
    if text in _ALIASES:
        return _ALIASES[text]
    one = _singular(text)
    return _ALIASES.get(one, one)


def _singular(word: str) -> str:
    if word.endswith("ies") and len(word) > 4:
        return word[:-3] + "y"
    if re.search(r"(ch|sh|x|ss)es$", word) or word in {"tomatoes", "potatoes"}:
        return word[:-2]
    if word.endswith("s") and not word.endswith("ss") and len(word) > 3:
        return word[:-1]
    return word


_AMOUNT = re.compile(r"^\s*(\d+(?:\.\d+)?)(?:\s*/\s*(\d+))?\s*")


def _portion(text: str, amount: float | None, grams: object) -> Portion | None:
    if not isinstance(grams, int | float) or grams <= 0:
        return None
    text = " ".join(text.split())
    # The amount can be part of the text ("1 cup, chopped", "0.5 cup").
    match = _AMOUNT.match(text)
    if match:
        whole, den = match.groups()
        parsed = float(whole) / float(den) if den else float(whole)
        amount = amount or parsed
        text = text[match.end() :]
    amount = amount or 1.0
    head = re.split(r"[,(]", text, maxsplit=1)[0].strip()
    if not head or amount <= 0:
        return None
    fluid = re.match(r"(fl oz|fluid ounces?)\b", head.lower())
    unit = "fl oz" if fluid else unit_key(head.split()[0])
    if unit in _SERVINGS:
        return None
    return Portion(unit=unit, text=text, grams=float(grams) / amount)


def parse_portions(food: dict) -> tuple[Portion, ...]:
    """Household measures from one FoodData Central food.

    Reads `foodPortions` (the full food format: Foundation foods name the unit in
    measureUnit, SR Legacy foods in modifier) and `foodMeasures` (search results).
    """
    portions: list[Portion] = []
    for p in food.get("foodPortions") or []:
        if not isinstance(p, dict):
            continue
        unit = (p.get("measureUnit") or {}).get("name") or ""
        if unit.lower() in {"undetermined", ""}:
            unit = ""
        text = " ".join(
            s
            for s in (unit, str(p.get("modifier") or ""), str(p.get("portionDescription") or ""))
            if s and s.lower() != "quantity not specified"
        )
        amount = p.get("amount") or p.get("value")
        found = _portion(
            text, float(amount) if isinstance(amount, int | float) else None, p.get("gramWeight")
        )
        if found:
            portions.append(found)
    for m in food.get("foodMeasures") or []:
        if not isinstance(m, dict):
            continue
        text = str(m.get("disseminationText") or m.get("modifier") or "")
        found = _portion(text, None, m.get("gramWeight"))
        if found:
            portions.append(found)
    return tuple(portions)


def usda_grams_per_unit(
    unit: str, name: str, estimate: float, portions: Sequence[Portion]
) -> float | None:
    """USDA's grams in one `unit` of the food, or None to keep Claude's estimate."""
    key = unit_key(unit)
    if not portions or not key or key in MASS:
        return None
    if key in VOLUME_TSP:
        volumes = [p for p in portions if p.unit in VOLUME_TSP]
        same = [p for p in volumes if p.unit == key]
        candidates = [p.grams / VOLUME_TSP[p.unit] * VOLUME_TSP[key] for p in same or volumes]
    else:
        same = [p.grams for p in portions if p.unit == key]
        names = {_singular(w) for w in re.findall(r"[a-z]+", name.lower())}
        whole = [p.grams for p in portions if p.unit in _SIZES] if key in names else []
        candidates = same or whole
    if not candidates:
        return None
    if not estimate > 0:
        return candidates[0]
    # USDA lists several sizes and forms ("large", "medium"; "cup, chopped", "cup, sliced"):
    # Claude's estimate picks the one it meant.
    best = min(candidates, key=lambda g: abs(math.log(g / estimate)))
    if not 1 / MAX_RATIO <= best / estimate <= MAX_RATIO:
        logger.warning(
            "USDA has %r of %r at %g g, far from the estimate of %g g; using the estimate",
            unit,
            name,
            best,
            estimate,
        )
        return None
    return round(best, 1)
