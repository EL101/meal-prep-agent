"""Swapping a meal on A5 for one of the user's past recipes."""

import uuid

import pytest
from sqlalchemy import select

from app.models.meal_plan import MealPlan
from app.schemas.plan import Equipment
from tests.conftest import make_token
from tests.plan_fakes import FakeDrafter, bowl, ingredient
from tests.test_auth import auth
from tests.test_plans import TZ, lock, plan_body, recipe_names, run_plan_jobs


@pytest.fixture
def token(settings) -> str:
    # Unlimited, so one user can have an earlier plan and a re-plan for the same week. Swaps
    # themselves don't need it.
    user_id = uuid.uuid4()
    settings.unlimited_plan_user_ids = [user_id]
    return make_token(sub=user_id)


def past_dishes(brief):
    """The first plan's dishes: one cheap bowl and one named for its never-include test."""
    out = []
    for s in brief.sessions:
        out.append(bowl(f"Old bowl {s.cook_day:%a}", s.cook_day))
        if s.dishes > 1:
            out.append(bowl(f"Satay bowl {s.cook_day:%a}", s.cook_day))
    return out


def this_weeks_dishes(brief):
    return [
        bowl(f"New bowl {s.cook_day:%a} {i + 1}", s.cook_day)
        for s in brief.sessions
        for i in range(s.dishes)
    ]


def two_plans(
    client, token, past=past_dishes, first_body: dict | None = None, **answers
) -> tuple[dict, dict]:
    """An earlier plan made with `past`, then this week's plan (a re-plan of it).

    `first_body` changes the earlier plan's request; `answers` this week's.
    """
    resp = client.post("/plans", json=plan_body(**(first_body or {})), headers=auth(token))
    assert resp.status_code == 202
    run_plan_jobs(client, FakeDrafter([past]))
    first = client.get(f"/plans/{resp.json()['id']}", headers=auth(token)).json()
    assert first["status"] == "ready", first["error"]

    body = {"tz": TZ}
    if answers:
        body["answers"] = first["inputs"] | answers
    resp = client.post(f"/plans/{first['id']}/replan", json=body, headers=auth(token))
    assert resp.status_code == 202, resp.text
    run_plan_jobs(client, FakeDrafter([this_weeks_dishes]))
    plan = client.get(f"/plans/{resp.json()['id']}", headers=auth(token)).json()
    assert plan["status"] == "ready", plan["error"]
    return first, plan


def past_url(plan, meal) -> str:
    return f"/plans/{plan['id']}/meals/{meal['id']}/past-recipes"


def swap_url(plan, meal) -> str:
    return f"/plans/{plan['id']}/meals/{meal['id']}/swap"


def first_meal_of(plan, name_prefix: str) -> dict:
    names = recipe_names(plan)
    return next(m for m in plan["meals"] if names[m["recipe_id"]].startswith(name_prefix))


def test_past_recipes_list_the_users_other_plans(client, token):
    first, plan = two_plans(client, token)
    meal = first_meal_of(plan, "New bowl Sun")
    resp = client.get(past_url(plan, meal), headers=auth(token))
    assert resp.status_code == 200, resp.text
    listed = resp.json()
    found = {r["name"]: r for r in listed}
    # This week's other dishes first, then the re-planned earlier plan's, one per name.
    own = set(recipe_names(plan).values()) - {recipe_names(plan)[meal["recipe_id"]]}
    assert [r["name"] for r in listed[: len(own)]] == [
        r["name"] for r in plan["recipes"] if r["name"] in own
    ]
    assert all(r["in_this_plan"] for r in listed[: len(own)])
    past = listed[len(own) :]
    assert {r["name"] for r in past} == set(recipe_names(first).values())
    assert all(r["week_start"] == first["week_start"] and not r["in_this_plan"] for r in past)
    assert len(listed) == len(found)
    assert found["Old bowl Sun"]["problems"] == []
    assert found["Old bowl Sun"]["kcal_per_serving"] > 0

    # Only for the plan's owner.
    other = make_token(sub=uuid.uuid4())
    assert client.get(past_url(plan, meal), headers=auth(other)).status_code == 404


def test_swap_replaces_the_dish_in_its_batch_and_reprices(client, token):
    first, plan = two_plans(client, token)
    names = recipe_names(plan)
    meal = first_meal_of(plan, "New bowl Sun 1")
    old_name = names[meal["recipe_id"]]
    batch = [m for m in plan["meals"] if m["recipe_id"] == meal["recipe_id"]]
    past = next(r for r in first["recipes"] if r["name"] == "Old bowl Sun")
    quota = client.get("/plans/quota", params={"tz": TZ}, headers=auth(token)).json()

    resp = client.post(swap_url(plan, meal), json={"recipe_id": past["id"]}, headers=auth(token))
    assert resp.status_code == 200, resp.text
    swapped = resp.json()
    assert swapped["id"] == plan["id"] and swapped["status"] == "ready"
    new_names = recipe_names(swapped)
    by_slot = {(m["date"], m["meal_number"]): m for m in swapped["meals"]}
    # Every meal of the old dish's batch now has the past recipe, cooked on this plan's day.
    for m in batch:
        assert new_names[by_slot[(m["date"], m["meal_number"])]["recipe_id"]] == "Old bowl Sun"
    assert old_name not in new_names.values()
    copy = next(r for r in swapped["recipes"] if r["name"] == "Old bowl Sun")
    assert copy["cook_day"] == next(r["cook_day"] for r in plan["recipes"] if r["name"] == old_name)
    assert copy["id"] != past["id"]
    assert copy["steps"] == past["steps"]
    # The other meals keep their dishes.
    for m in plan["meals"]:
        if m["recipe_id"] != meal["recipe_id"]:
            kept = by_slot[(m["date"], m["meal_number"])]
            assert new_names[kept["recipe_id"]] == names[m["recipe_id"]]
    assert len(swapped["recipes"]) == len(plan["recipes"])

    # Re-priced under the same cap, with the grocery list to match.
    assert swapped["est_total_cents"] <= swapped["budget_cents"] * 0.95
    assert swapped["est_total_cents"] == sum(g["price_cents"] for g in swapped["grocery_items"])
    portions = sum(m["portion"] for m in swapped["meals"])
    assert sum(r["batch_servings"] for r in swapped["recipes"]) == pytest.approx(portions)

    # Free: no new plan and the quota is as it was. (The pricer has no Claude: a call fails.)
    assert client.get("/plans/quota", params={"tz": TZ}, headers=auth(token)).json() == quota
    current = client.get("/plans/current", headers=auth(token)).json()
    assert current["id"] == plan["id"] and recipe_names(current) == new_names
    # The earlier plan is untouched.
    old = client.get(f"/plans/{first['id']}", headers=auth(token)).json()
    assert old == first


def test_locked_meals_keep_their_dish_and_portion(client, token):
    first, plan = two_plans(client, token)
    names = recipe_names(plan)
    meal = first_meal_of(plan, "New bowl Sun 1")
    batch = [m for m in plan["meals"] if m["recipe_id"] == meal["recipe_id"]]
    locked = next(m for m in batch if m["id"] != meal["id"])
    lock(client, token, plan, locked)
    past = next(r for r in first["recipes"] if r["name"] == "Old bowl Sun")

    resp = client.post(swap_url(plan, meal), json={"recipe_id": past["id"]}, headers=auth(token))
    assert resp.status_code == 200, resp.text
    swapped = resp.json()
    new_names = recipe_names(swapped)
    by_slot = {(m["date"], m["meal_number"]): m for m in swapped["meals"]}
    kept = by_slot[(locked["date"], locked["meal_number"])]
    assert new_names[kept["recipe_id"]] == names[locked["recipe_id"]]
    assert kept["locked"] is True and kept["portion"] == locked["portion"]
    assert sum(m["locked"] for m in swapped["meals"]) == 1
    # The old dish stays for the locked meal, so the batch's cook day gains a dish.
    assert len(swapped["recipes"]) == len(plan["recipes"]) + 1
    tapped = by_slot[(meal["date"], meal["meal_number"])]
    assert new_names[tapped["recipe_id"]] == "Old bowl Sun"

    # A locked meal itself can't be swapped.
    resp = client.post(swap_url(swapped, kept), json={"recipe_id": past["id"]}, headers=auth(token))
    assert resp.status_code == 409


def test_never_include_blocks_a_past_recipe(client, token):
    _, plan = two_plans(client, token, restricted_ingredients=["satay"])
    meal = first_meal_of(plan, "New bowl Sun")
    found = {r["name"]: r for r in client.get(past_url(plan, meal), headers=auth(token)).json()}
    assert "never-include" in found["Satay bowl Sun"]["problems"][0]

    resp = client.post(
        swap_url(plan, meal), json={"recipe_id": found["Satay bowl Sun"]["id"]}, headers=auth(token)
    )
    assert resp.status_code == 422
    assert "never-include" in resp.json()["detail"]["message"]
    assert client.get(f"/plans/{plan['id']}", headers=auth(token)).json() == plan

    # The plan keeps Claude's expansion of the tags, which swaps check against.
    async def analysis():
        async with client.sessionmaker() as session:
            row = await session.scalar(select(MealPlan).where(MealPlan.id == uuid.UUID(plan["id"])))
            return row.analysis

    assert "satay butter" in client.portal.call(analysis)["restricted_terms"]


def test_equipment_and_cook_time_block_a_past_recipe(client, token):
    def past(brief):
        sunday, wednesday = (s.cook_day for s in brief.sessions)
        return [
            bowl("Smoothie bowl", sunday, equipment=[Equipment.BLENDER]),
            bowl("Slow bowl", sunday, active_minutes=75),
            bowl("Old bowl Wed", wednesday),
            bowl("Other bowl Wed", wednesday),
        ]

    # The earlier plan had a blender and longer sessions; this week's has neither.
    first, plan = two_plans(
        client,
        token,
        past=past,
        first_body={"equipment": ["oven", "stovetop", "blender"], "session_minutes": 120},
        equipment=["oven", "stovetop"],
        session_minutes=90,
    )
    assert {"Smoothie bowl", "Slow bowl"} <= set(recipe_names(first).values())
    meal = first_meal_of(plan, "New bowl Sun")
    found = {r["name"]: r for r in client.get(past_url(plan, meal), headers=auth(token)).json()}
    assert "equipment" in found["Smoothie bowl"]["problems"][0]
    # 75 minutes beside the other 30-minute dish is over the 90-minute session.
    assert "hands-on" in found["Slow bowl"]["problems"][0]


def test_a_swap_over_budget_goes_through_and_says_so(client, token):
    def past(brief):
        pricey = [
            ingredient(
                "wagyu",
                200,
                est_package_grams=200,
                est_package_price_cents=5000,
                est_kcal_per_100g=250,
                est_protein_g_per_100g=20,
            )
        ]
        return [bowl("Wagyu bowl", brief.sessions[0].cook_day, ingredients=pricey)]

    # The first plan can't fit Wagyu either, so make it with a big budget.
    resp = client.post("/plans", json=plan_body(budget_cents=50_000), headers=auth(token))
    run_plan_jobs(client, FakeDrafter([lambda b: past(b) + this_weeks_dishes(b)[1:]]))
    first = client.get(f"/plans/{resp.json()['id']}", headers=auth(token)).json()
    assert first["status"] == "ready", first["error"]
    resp = client.post(
        f"/plans/{first['id']}/replan",
        json={"tz": TZ, "answers": first["inputs"] | {"budget_cents": 6000}},
        headers=auth(token),
    )
    run_plan_jobs(client, FakeDrafter([this_weeks_dishes]))
    plan = client.get(f"/plans/{resp.json()['id']}", headers=auth(token)).json()
    assert plan["status"] == "ready", plan["error"]

    meal = first_meal_of(plan, "New bowl Sun")
    wagyu = next(r for r in first["recipes"] if r["name"] == "Wagyu bowl")
    resp = client.post(swap_url(plan, meal), json={"recipe_id": wagyu["id"]}, headers=auth(token))
    assert resp.status_code == 200, resp.text
    swapped = resp.json()
    assert "Wagyu bowl" in recipe_names(swapped).values()
    # Over budget, as cheaply as the dishes allow, and the plan says by how much.
    assert swapped["est_total_cents"] > swapped["budget_cents"]
    assert swapped["est_total_cents"] == sum(g["price_cents"] for g in swapped["grocery_items"])
    over = (swapped["est_total_cents"] - swapped["budget_cents"]) / 100
    assert swapped["notes"] == [
        f"This week is ${over:,.2f} over your $60 budget, at "
        f"${swapped['est_total_cents'] / 100:,.2f}.".replace(".00", "")
    ]


def test_a_plan_changed_during_the_swap_isnt_overwritten(client, token, monkeypatch):
    from app.models.planned_meal import PlannedMeal
    from app.services.plan_generation import PlanGenerator

    first, plan = two_plans(client, token)
    meal = first_meal_of(plan, "New bowl Sun 1")
    other = next(m for m in plan["meals"] if m["recipe_id"] != meal["recipe_id"])
    past = next(r for r in first["recipes"] if r["name"] == "Old bowl Sun")
    reprice = PlanGenerator.reprice

    async def lock_meanwhile(self, *args, **kwargs):
        # Another device locks a meal while this swap is solving.
        async with client.sessionmaker() as session:
            row = await session.get(PlannedMeal, uuid.UUID(other["id"]))
            row.locked = True
            await session.commit()
        return await reprice(self, *args, **kwargs)

    monkeypatch.setattr(PlanGenerator, "reprice", lock_meanwhile)
    resp = client.post(swap_url(plan, meal), json={"recipe_id": past["id"]}, headers=auth(token))
    assert resp.status_code == 409
    after = client.get(f"/plans/{plan['id']}", headers=auth(token)).json()
    assert recipe_names(after) == recipe_names(plan)
    assert next(m for m in after["meals"] if m["id"] == other["id"])["locked"] is True


def test_swap_rules(client, token):
    first, plan = two_plans(client, token)
    meal = first_meal_of(plan, "New bowl Sun")
    past = first["recipes"][0]
    resp = client.post(
        swap_url(plan, meal), json={"recipe_id": str(uuid.uuid4())}, headers=auth(token)
    )
    assert resp.status_code == 404
    # The meal's own dish isn't a swap.
    resp = client.post(
        swap_url(plan, meal), json={"recipe_id": meal["recipe_id"]}, headers=auth(token)
    )
    assert resp.status_code == 422
    other = make_token(sub=uuid.uuid4())
    resp = client.post(swap_url(plan, meal), json={"recipe_id": past["id"]}, headers=auth(other))
    assert resp.status_code == 404


def test_swap_to_another_dish_of_the_same_cook_day(client, token):
    _, plan = two_plans(client, token)
    names = recipe_names(plan)
    meal = first_meal_of(plan, "New bowl Sun 1")
    batch = [m for m in plan["meals"] if m["recipe_id"] == meal["recipe_id"]]
    target = next(r for r in plan["recipes"] if r["name"] == "New bowl Sun 2")

    resp = client.post(swap_url(plan, meal), json={"recipe_id": target["id"]}, headers=auth(token))
    assert resp.status_code == 200, resp.text
    swapped = resp.json()
    new_names = recipe_names(swapped)
    # Nothing new is cooked: the batch's meals move to the other Sunday dish.
    assert len(swapped["recipes"]) == len(plan["recipes"]) - 1
    assert names[meal["recipe_id"]] not in new_names.values()
    by_slot = {(m["date"], m["meal_number"]): m for m in swapped["meals"]}
    for m in batch:
        assert new_names[by_slot[(m["date"], m["meal_number"])]["recipe_id"]] == "New bowl Sun 2"
    assert swapped["est_total_cents"] <= swapped["budget_cents"] * 0.95


def test_swap_to_a_dish_from_another_cook_day_cooks_it_again(client, token):
    _, plan = two_plans(client, token)
    meal = first_meal_of(plan, "New bowl Sun 1")
    sunday = next(r["cook_day"] for r in plan["recipes"] if r["name"] == "New bowl Sun 1")
    wednesday = next(r for r in plan["recipes"] if r["name"] == "New bowl Wed 1")
    listed = {r["id"]: r for r in client.get(past_url(plan, meal), headers=auth(token)).json()}
    assert listed[wednesday["id"]]["in_this_plan"] and listed[wednesday["id"]]["problems"] == []

    resp = client.post(
        swap_url(plan, meal), json={"recipe_id": wednesday["id"]}, headers=auth(token)
    )
    assert resp.status_code == 200, resp.text
    swapped = resp.json()
    cooked = sorted(r["cook_day"] for r in swapped["recipes"] if r["name"] == "New bowl Wed 1")
    assert cooked == sorted([sunday, wednesday["cook_day"]])
    assert len(swapped["recipes"]) == len(plan["recipes"])


def test_plans_made_before_swaps_cant_swap(client, token):
    first, plan = two_plans(client, token)
    meal = first_meal_of(plan, "New bowl Sun")
    past = next(r for r in first["recipes"] if r["name"] == "Old bowl Sun")

    async def forget_analysis():
        # As on plans made before the expanded never-include terms were kept.
        async with client.sessionmaker() as session:
            row = await session.get(MealPlan, uuid.UUID(plan["id"]))
            row.analysis = None
            await session.commit()

    client.portal.call(forget_analysis)
    resp = client.get(past_url(plan, meal), headers=auth(token))
    assert resp.status_code == 409
    assert "before swaps" in resp.json()["detail"]
    resp = client.post(swap_url(plan, meal), json={"recipe_id": past["id"]}, headers=auth(token))
    assert resp.status_code == 409
    assert client.get(f"/plans/{plan['id']}", headers=auth(token)).json() == plan
