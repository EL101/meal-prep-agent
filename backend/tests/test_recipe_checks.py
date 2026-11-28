from datetime import date

import pytest

from app.schemas.plan import Equipment
from app.services.recipe_checks import (
    fit_session_time,
    is_staple,
    recipe_problems,
    restricted_hits,
)
from tests.plan_fakes import bowl, ingredient

SUNDAY = date(2026, 11, 29)


def test_never_include_matches_ingredients_name_and_steps():
    recipe = bowl(
        "Satay noodles",
        SUNDAY,
        ingredients=[ingredient("Peanut Butter", 30), ingredient("rice noodles", 100)],
        steps=["Toss with the sauce.", "Top with chopped cashews."],
    )
    assert restricted_hits(recipe, ["peanut", "cashew", "satay", "shrimp"]) == [
        "peanut",
        "cashew",
        "satay",
    ]


@pytest.mark.parametrize(
    ("term", "ingredient_name", "hit"),
    [
        ("peanuts", "peanut oil", True),  # plural tag, singular ingredient
        ("peanut", "Roasted Peanuts", True),
        ("egg", "eggs", True),
        ("tomatoes", "tomato paste", True),
        ("berries", "strawberry", False),  # different word, Claude's expansion covers it
        ("berry", "mixed berries", True),
        ("pea", "peanut butter", False),  # whole words only
        ("soy sauce", "soy sauce", True),
        ("soy sauce", "sauce", False),
        ("milk", "buttermilk", False),
        ("jalapeño", "jalapeno peppers", True),  # accents don't matter, either way round
        ("jalapeno", "Jalapeño", True),
        ("crème fraîche", "creme fraiche", True),
        ("味噌", "味噌", True),  # non-Latin terms match too
        ("味噌", "白味噌汁", True),  # no spaces between words in Japanese or Chinese
        ("味噌", "醤油", False),
        ("арахис", "Арахис жареный", True),
    ],
)
def test_never_include_word_matching(term, ingredient_name, hit):
    recipe = bowl("Dish", SUNDAY, ingredients=[ingredient(ingredient_name, 10)], steps=[])
    assert bool(restricted_hits(recipe, [term])) is hit


def test_clean_recipe_passes():
    assert (
        recipe_problems(
            bowl("Bowl", SUNDAY),
            equipment=[Equipment.STOVETOP],
            restricted_terms=["peanut"],
            needs_freezing=False,
        )
        == []
    )


def test_equipment_must_be_selected():
    recipe = bowl("Air fryer wings", SUNDAY, equipment=[Equipment.AIR_FRYER, Equipment.STOVETOP])
    problems = recipe_problems(
        recipe, equipment=[Equipment.STOVETOP], restricted_terms=[], needs_freezing=False
    )
    assert problems == ["Air fryer wings needs equipment the user doesn't have (air_fryer)"]


def test_no_equipment_selected_means_stovetop_oven_microwave():
    ok = bowl("Bake", SUNDAY, equipment=[Equipment.OVEN])
    blender = bowl("Smoothie", SUNDAY, equipment=[Equipment.BLENDER])
    kwargs = {"equipment": [], "restricted_terms": [], "needs_freezing": False}
    assert recipe_problems(ok, **kwargs) == []
    assert recipe_problems(blender, **kwargs) != []


def test_long_windows_need_freezer_friendly_dishes():
    salad = bowl("Salad", SUNDAY, freezer_friendly=False)
    kwargs = {"equipment": [Equipment.STOVETOP], "restricted_terms": []}
    assert recipe_problems(salad, needs_freezing=False, **kwargs) == []
    assert recipe_problems(salad, needs_freezing=True, **kwargs) == [
        "Salad must freeze well, since its batch covers over 4 days"
    ]


def test_session_time_drops_the_longest_dishes_first():
    quick, slow, mid = (
        bowl("Quick", SUNDAY, active_minutes=20),
        bowl("Slow", SUNDAY, active_minutes=70),
        bowl("Mid", SUNDAY, active_minutes=40),
    )
    kept, dropped = fit_session_time([quick, slow, mid], 90)
    assert [r.name for r in kept] == ["Quick", "Mid"]
    assert [r.name for r in dropped] == ["Slow"]

    kept, dropped = fit_session_time([quick, mid], 60)
    assert [r.name for r in kept] == ["Quick", "Mid"] and dropped == []

    kept, _ = fit_session_time([bowl("Too long", SUNDAY, active_minutes=100)], 90)
    assert kept == []


@pytest.mark.parametrize(
    ("name", "staple"),
    [
        ("salt", True),
        ("black pepper", True),
        ("olive oil", True),
        ("bell pepper", False),
        ("sesame oil", False),
        ("red peppers", False),
    ],
)
def test_staples(name, staple):
    assert is_staple(name) is staple
