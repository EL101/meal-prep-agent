import uuid
from datetime import UTC, date, datetime, timedelta

import pytest
from sqlalchemy import select

from app.config import Settings
from app.models.meal_plan import MealPlan
from app.services import plan as plan_service
from app.services.nutrition import NoNutritionSource
from app.services.plan_generation import PlanGenerator, run_plan_job
from app.services.plan_jobs import build_generator
from tests.conftest import make_token
from tests.plan_fakes import FakeDrafter, FakeNutrition
from tests.test_auth import auth

TZ = "America/New_York"


def plan_body(**overrides) -> dict:
    body = {
        "budget_cents": 6000,
        "store": {"name": "Kroger, Main St"},
        "daily_kcal": 2200,
        "daily_protein_g": 160,
        "cook_days": ["sun", "wed"],
        "meals_per_day": 3,
        "session_minutes": 90,
        "equipment": ["oven", "stovetop"],
        "preferences": "  Easy recipes with few dishes.  ",
        "restricted_ingredients": ["Peanuts", " mushrooms ", "peanuts", ""],
        "inventory": [{"name": "Eggs", "quantity": 6}],
        "tz": TZ,
    }
    return body | overrides


@pytest.fixture
def user_token() -> str:
    return make_token(sub=uuid.uuid4())


def run_plan_jobs(client, drafter: FakeDrafter | None = None) -> None:
    """Run every queued plan job, as the arq worker would, with fake Claude and USDA."""
    while client.plan_queue.plan_ids:
        plan_id = client.plan_queue.plan_ids.pop(0)
        client.portal.call(
            run_plan_job,
            client.sessionmaker,
            plan_id,
            lambda: PlanGenerator(drafter or FakeDrafter(), FakeNutrition(), Settings()),
        )


def make_plan(client, token: str, **overrides) -> dict:
    """POST a plan, run its job, and read it back."""
    resp = client.post("/plans", json=plan_body(**overrides), headers=auth(token))
    assert resp.status_code == 202, resp.text
    run_plan_jobs(client)
    return client.get(f"/plans/{resp.json()['id']}", headers=auth(token)).json()


def test_plans_require_sign_in(client):
    assert client.post("/plans", json=plan_body()).status_code == 401
    assert client.get("/plans/current").status_code == 401


def test_create_plan_queues_a_pending_plan(client, user_token):
    resp = client.post("/plans", json=plan_body(), headers=auth(user_token))
    assert resp.status_code == 202
    plan = resp.json()
    assert plan["status"] == "pending"
    assert plan["recipes"] == [] and plan["meals"] == [] and plan["grocery_items"] == []
    assert client.plan_queue.plan_ids == [uuid.UUID(plan["id"])]
    assert datetime.fromisoformat(plan["week_start"]).weekday() == 6  # a Sunday


def test_the_job_fills_in_a_full_week(client, user_token):
    plan = make_plan(client, user_token)
    assert plan["status"] == "ready" and plan["error"] is None

    # Sunday and Wednesday at 90 minutes: 2 dishes each.
    assert len(plan["recipes"]) == 4
    # 3 numbered meals on each of 7 days.
    assert len(plan["meals"]) == 21
    assert {m["meal_number"] for m in plan["meals"]} == {1, 2, 3}
    portions = sum(m["portion"] for m in plan["meals"])
    assert sum(r["batch_servings"] for r in plan["recipes"]) == pytest.approx(portions)
    assert all(0.5 <= m["portion"] <= 2 for m in plan["meals"])
    # Sunday covers 3 days and Wednesday 4, so nothing needs freezing.
    assert not any(r["needs_freezing"] for r in plan["recipes"])
    assert not any(m["freeze"] for m in plan["meals"])

    # The budget is a ceiling, with the 95% target.
    assert plan["est_total_cents"] <= plan["budget_cents"] * 0.95
    assert plan["est_total_cents"] == sum(g["price_cents"] for g in plan["grocery_items"])
    assert abs(plan["avg_kcal"] - 2200) <= 220
    assert abs(plan["avg_protein_g"] - 160) <= 16
    bought = {g["name"]: g for g in plan["grocery_items"] if not g["in_kitchen"]}
    assert bought["Chicken breast"]["price_source"] == "bls"
    assert bought["Broccoli"]["price_source"] == "estimate"
    assert bought["Chicken breast"]["category"] == "meat"
    # Oil is assumed on hand.
    oil = next(g for g in plan["grocery_items"] if g["name"] == "Olive oil")
    assert oil["in_kitchen"] and oil["price_cents"] == 0

    async def tokens() -> tuple:
        async with client.sessionmaker() as session:
            row = await session.get(MealPlan, uuid.UUID(plan["id"]))
            return row.claude_input_tokens, row.claude_output_tokens

    assert client.portal.call(tokens) == (1100, 2050)


def test_meals_start_on_the_first_cook_day(client, user_token):
    plan = make_plan(client, user_token, cook_days=["tue", "fri"])
    recipes = {r["id"]: r for r in plan["recipes"]}
    dates = sorted({m["date"] for m in plan["meals"]})
    assert len(dates) == 7
    assert datetime.fromisoformat(dates[0]).weekday() == 1  # Tuesday
    for meal in plan["meals"]:
        assert meal["date"] >= recipes[meal["recipe_id"]]["cook_day"]


def test_one_cook_day_and_few_meals(client, user_token):
    plan = make_plan(client, user_token, cook_days=["sun"], meals_per_day=1, session_minutes=180)
    assert len(plan["meals"]) == 7
    assert all(r["batch_servings"] > 0 for r in plan["recipes"])
    # One Sunday batch for 7 days: Thursday on gets frozen, and dishes with frozen portions
    # say so.
    frozen = [m for m in plan["meals"] if m["freeze"]]
    assert [m["date"] for m in frozen] == sorted({m["date"] for m in plan["meals"]})[4:]
    recipes = {r["id"]: r for r in plan["recipes"]}
    for meal in plan["meals"]:
        if meal["freeze"]:
            assert recipes[meal["recipe_id"]]["needs_freezing"]


def test_a_plan_that_cant_fit_fails_and_frees_the_quota(client, user_token):
    plan = make_plan(client, user_token, budget_cents=1000)
    assert plan["status"] == "failed"
    assert "Couldn't fit a week of meals under $10" in plan["error"]
    assert plan["recipes"] == [] and plan["est_total_cents"] is None
    # Failed plans don't count, so the user can try again.
    assert client.post("/plans", json=plan_body(), headers=auth(user_token)).status_code == 202


def test_the_job_refreshes_prices_before_reading_them(client, user_token):
    from app.repositories.grocery_price import GroceryPriceRepository

    async def refresh(session) -> None:
        await GroceryPriceRepository(session).save(
            "chicken_breast", "APU0000FF1101", 900, "2026-10", datetime.now(UTC)
        )
        await session.commit()

    resp = client.post("/plans", json=plan_body(), headers=auth(user_token))
    client.portal.call(
        run_plan_job,
        client.sessionmaker,
        client.plan_queue.plan_ids.pop(),
        lambda: PlanGenerator(FakeDrafter(), FakeNutrition(), Settings(), refresh_prices=refresh),
    )
    plan = client.get(f"/plans/{resp.json()['id']}", headers=auth(user_token)).json()
    chicken = next(g for g in plan["grocery_items"] if g["name"] == "Chicken breast")
    assert chicken["price_cents"] == 900 * chicken["quantity"]


def test_a_price_read_failure_falls_back_to_seed_prices(client, user_token):
    async def broken(session) -> None:
        raise RuntimeError("db hiccup")

    resp = client.post("/plans", json=plan_body(), headers=auth(user_token))
    client.portal.call(
        run_plan_job,
        client.sessionmaker,
        client.plan_queue.plan_ids.pop(),
        lambda: PlanGenerator(FakeDrafter(), FakeNutrition(), Settings(), refresh_prices=broken),
    )
    plan = client.get(f"/plans/{resp.json()['id']}", headers=auth(user_token)).json()
    assert plan["status"] == "ready"


def test_a_price_table_read_failure_uses_seed_prices(client, user_token, monkeypatch):
    from app.repositories.grocery_price import GroceryPriceRepository
    from app.services.pricing import bls_items

    async def broken(self):
        raise RuntimeError("db hiccup")

    monkeypatch.setattr(GroceryPriceRepository, "unit_prices", broken)
    plan = make_plan(client, user_token)
    assert plan["status"] == "ready"
    chicken = next(g for g in plan["grocery_items"] if g["name"] == "Chicken breast")
    seed = bls_items()["chicken_breast"].package.price_cents
    assert chicken["price_cents"] == seed * chicken["quantity"]


def test_a_plan_past_its_deadline_fails_instead_of_staying_pending(client, user_token):
    import anyio

    class SlowDrafter(FakeDrafter):
        async def draft(self, brief):
            await anyio.sleep(5)
            return await super().draft(brief)

    resp = client.post("/plans", json=plan_body(), headers=auth(user_token))
    client.portal.call(
        run_plan_job,
        client.sessionmaker,
        client.plan_queue.plan_ids.pop(),
        lambda: PlanGenerator(SlowDrafter(), FakeNutrition(), Settings(plan_deadline_seconds=1)),
    )
    plan = client.get(f"/plans/{resp.json()['id']}", headers=auth(user_token)).json()
    assert plan["status"] == "failed" and "took too long" in plan["error"]


def test_a_price_refresh_past_the_deadline_fails_the_plan(client, user_token):
    import anyio

    from app.repositories.grocery_price import GroceryPriceRepository

    async def slow_refresh(session) -> None:
        await GroceryPriceRepository(session).save(
            "chicken_breast", "APU0000FF1101", 900, "2026-10", datetime.now(UTC)
        )
        await anyio.sleep(5)

    resp = client.post("/plans", json=plan_body(), headers=auth(user_token))
    client.portal.call(
        run_plan_job,
        client.sessionmaker,
        client.plan_queue.plan_ids.pop(),
        lambda: PlanGenerator(
            FakeDrafter(),
            FakeNutrition(),
            Settings(plan_deadline_seconds=1),
            refresh_prices=slow_refresh,
        ),
    )
    plan = client.get(f"/plans/{resp.json()['id']}", headers=auth(user_token)).json()
    assert plan["status"] == "failed" and "took too long" in plan["error"]


def test_a_slow_receipt_price_read_fails_the_plan_by_its_deadline(client, user_token, monkeypatch):
    import anyio

    from app.services import plan_generation

    async def slow_receipts(session, user_id, request):
        await anyio.sleep(5)
        return {}, []

    monkeypatch.setattr(plan_generation, "plan_receipt_prices", slow_receipts)
    resp = client.post("/plans", json=plan_body(), headers=auth(user_token))
    client.portal.call(
        run_plan_job,
        client.sessionmaker,
        client.plan_queue.plan_ids.pop(),
        lambda: PlanGenerator(FakeDrafter(), FakeNutrition(), Settings(plan_deadline_seconds=1)),
    )
    plan = client.get(f"/plans/{resp.json()['id']}", headers=auth(user_token)).json()
    assert plan["status"] == "failed" and "took too long" in plan["error"]


def test_missing_anthropic_key_fails_the_plan(client, user_token):
    resp = client.post("/plans", json=plan_body(), headers=auth(user_token))
    plan_id = client.plan_queue.plan_ids.pop()
    client.portal.call(
        run_plan_job,
        client.sessionmaker,
        plan_id,
        lambda: build_generator(Settings(anthropic_api_key=""), NoNutritionSource()),
    )
    plan = client.get(f"/plans/{resp.json()['id']}", headers=auth(user_token)).json()
    assert plan["status"] == "failed" and "no Anthropic key" in plan["error"]


def test_a_queue_outage_fails_the_plan(client, user_token):
    async def broken(plan_id):
        raise ConnectionError("redis down")

    client.plan_queue.enqueue = broken
    plan = client.post("/plans", json=plan_body(), headers=auth(user_token)).json()
    assert plan["status"] == "failed" and plan["error"]


def test_get_plan_only_for_its_owner(client, user_token):
    plan_id = client.post("/plans", json=plan_body(), headers=auth(user_token)).json()["id"]
    assert client.get(f"/plans/{plan_id}", headers=auth(user_token)).json()["id"] == plan_id
    other = make_token(sub=uuid.uuid4())
    assert client.get(f"/plans/{plan_id}", headers=auth(other)).status_code == 404
    missing = client.get(f"/plans/{uuid.uuid4()}", headers=auth(user_token))
    assert missing.status_code == 404


def test_current_plan(client, user_token):
    assert client.get("/plans/current", headers=auth(user_token)).status_code == 404
    plan_id = client.post("/plans", json=plan_body(), headers=auth(user_token)).json()["id"]
    # A pending plan isn't the current one yet.
    assert client.get("/plans/current", headers=auth(user_token)).status_code == 404
    run_plan_jobs(client)
    assert client.get("/plans/current", headers=auth(user_token)).json()["id"] == plan_id


def test_defaults_come_from_the_last_plan(client, user_token):
    first = client.get("/plans/defaults", headers=auth(user_token))
    assert first.json() == {"inputs": None}

    client.post("/plans", json=plan_body(), headers=auth(user_token))
    inputs = client.get("/plans/defaults", headers=auth(user_token)).json()["inputs"]
    assert inputs["budget_cents"] == 6000
    assert inputs["preferences"] == "Easy recipes with few dishes."
    assert inputs["restricted_ingredients"] == ["peanuts", "mushrooms"]
    # Per-week answers aren't defaults.
    assert "inventory" not in inputs and "tz" not in inputs


def test_one_plan_per_week(client, user_token):
    first = client.post("/plans", json=plan_body(), headers=auth(user_token))
    assert first.status_code == 202
    second = client.post("/plans", json=plan_body(), headers=auth(user_token))
    assert second.status_code == 429
    assert "resets_at" in second.json()["detail"]
    # While the first plan is still being made, the 429 points to it, so an app that lost the
    # first response can still find the plan and wait for it.
    assert second.json()["detail"]["pending_plan_id"] == first.json()["id"]

    run_plan_jobs(client)
    third = client.post("/plans", json=plan_body(), headers=auth(user_token))
    assert third.status_code == 429
    assert third.json()["detail"]["pending_plan_id"] is None

    quota = client.get("/plans/quota", params={"tz": TZ}, headers=auth(user_token)).json()
    assert quota["used"] == 1 and quota["limit"] == 1 and quota["remaining"] == 0
    resets_at = datetime.fromisoformat(quota["resets_at"])
    assert resets_at.weekday() == 0 and resets_at.hour == 0  # midnight Monday, local
    assert timedelta(0) < resets_at - datetime.now(UTC) <= timedelta(days=8)


@pytest.mark.parametrize(
    ("now", "week_start"),
    [
        # Saturday evening in New York plans the week starting the next day.
        (datetime(2026, 11, 28, 23, 0, tzinfo=UTC), date(2026, 11, 29)),
        # On Sunday the plan is still for the week starting that day...
        (datetime(2026, 11, 29, 15, 0, tzinfo=UTC), date(2026, 11, 29)),
        # ...from Monday on, it's for the week after.
        (datetime(2026, 11, 30, 15, 0, tzinfo=UTC), date(2026, 12, 6)),
    ],
)
def test_target_week(now, week_start):
    assert plan_service.target_week(TZ, now) == week_start


def test_other_weeks_plans_and_failed_plans_dont_count(client, user_token):
    client.post("/plans", json=plan_body(), headers=auth(user_token))

    async def move_plans_back_a_week() -> None:
        async with client.sessionmaker() as session:
            for plan in (await session.execute(select(MealPlan))).scalars():
                plan.week_start -= timedelta(days=7)
            await session.commit()

    client.portal.call(move_plans_back_a_week)
    assert client.post("/plans", json=plan_body(), headers=auth(user_token)).status_code == 202

    async def fail_plans() -> None:
        async with client.sessionmaker() as session:
            for plan in (await session.execute(select(MealPlan))).scalars():
                plan.status = "failed"
            await session.commit()

    client.portal.call(fail_plans)
    assert client.post("/plans", json=plan_body(), headers=auth(user_token)).status_code == 202


def test_unlimited_accounts_have_no_quota(client, settings):
    user_id = uuid.uuid4()
    settings.unlimited_plan_user_ids = [user_id]
    token = make_token(sub=user_id)
    for _ in range(3):
        assert client.post("/plans", json=plan_body(), headers=auth(token)).status_code == 202
    quota = client.get("/plans/quota", params={"tz": TZ}, headers=auth(token)).json()
    assert quota["used"] == 3 and quota["limit"] is None and quota["remaining"] is None


def test_lock_a_meal(client, user_token):
    plan = make_plan(client, user_token)
    meal_id = plan["meals"][0]["id"]
    url = f"/plans/{plan['id']}/meals/{meal_id}"
    resp = client.patch(url, json={"locked": True}, headers=auth(user_token))
    assert resp.status_code == 200 and resp.json()["locked"] is True
    reread = client.get(f"/plans/{plan['id']}", headers=auth(user_token)).json()
    assert reread["meals"][0]["locked"] is True

    other = make_token(sub=uuid.uuid4())
    assert client.patch(url, json={"locked": False}, headers=auth(other)).status_code == 404
    wrong_meal = f"/plans/{plan['id']}/meals/{uuid.uuid4()}"
    assert (
        client.patch(wrong_meal, json={"locked": True}, headers=auth(user_token)).status_code == 404
    )


@pytest.mark.parametrize(
    "overrides",
    [
        {"budget_cents": 500},
        {"session_minutes": 20},
        {"session_minutes": 195},
        {"meals_per_day": 7},
        {"cook_days": []},
        {"cook_days": ["sun", "sun"]},
        {"equipment": ["grill"]},
        {"tz": "Mars/Olympus_Mons"},
        {"preferences": "x" * 501},
    ],
)
def test_invalid_requests_are_rejected(client, user_token, overrides):
    resp = client.post("/plans", json=plan_body(**overrides), headers=auth(user_token))
    assert resp.status_code == 422


def test_quota_rejects_unknown_time_zone(client, user_token):
    resp = client.get("/plans/quota", params={"tz": "Nowhere"}, headers=auth(user_token))
    assert resp.status_code == 422


@pytest.fixture
def unlimited_token(settings) -> str:
    user_id = uuid.uuid4()
    settings.unlimited_plan_user_ids = [user_id]
    return make_token(sub=user_id)


def new_bowls(brief):
    """Bowls named apart from the first plan's, so kept dishes are easy to tell from new ones."""
    from tests.plan_fakes import bowl

    return [
        bowl(f"New bowl {s.cook_day:%a} {i + 1}", s.cook_day)
        for s in brief.sessions
        for i in range(s.dishes)
    ]


def lock(client, token, plan, meal) -> None:
    url = f"/plans/{plan['id']}/meals/{meal['id']}"
    assert client.patch(url, json={"locked": True}, headers=auth(token)).status_code == 200


def recipe_names(plan) -> dict[str, str]:
    return {r["id"]: r["name"] for r in plan["recipes"]}


def test_replan_keeps_locked_meals(client, unlimited_token):
    plan = make_plan(client, unlimited_token)
    names = recipe_names(plan)
    locked = [plan["meals"][0], plan["meals"][4]]
    for meal in locked:
        lock(client, unlimited_token, plan, meal)

    resp = client.post(
        f"/plans/{plan['id']}/replan", json={"tz": TZ}, headers=auth(unlimited_token)
    )
    assert resp.status_code == 202, resp.text
    pending = resp.json()
    assert pending["status"] == "pending" and pending["replan_of_id"] == plan["id"]
    assert pending["week_start"] == plan["week_start"]

    drafter = FakeDrafter([new_bowls])
    run_plan_jobs(client, drafter)
    new = client.get(f"/plans/{pending['id']}", headers=auth(unlimited_token)).json()
    assert new["status"] == "ready", new["error"]
    new_names = recipe_names(new)
    by_slot = {(m["date"], m["meal_number"]): m for m in new["meals"]}
    for meal in locked:
        kept = by_slot[(meal["date"], meal["meal_number"])]
        assert new_names[kept["recipe_id"]] == names[meal["recipe_id"]]
        assert kept["locked"] is True
    # Only the locked meals stay locked, and Claude was told which dishes are kept.
    assert sum(m["locked"] for m in new["meals"]) == len(locked)
    kept_names = {names[m["recipe_id"]] for m in locked}
    assert set(drafter.briefs[0].kept_dishes) == kept_names
    assert sum(s.dishes for s in drafter.briefs[0].sessions) == len(plan["recipes"]) - len(
        kept_names
    )
    assert new["est_total_cents"] <= new["budget_cents"]
    # The re-plan is now the current plan; the old one is untouched.
    current = client.get("/plans/current", headers=auth(unlimited_token)).json()
    assert current["id"] == new["id"]
    old = client.get(f"/plans/{plan['id']}", headers=auth(unlimited_token)).json()
    assert recipe_names(old) == names


def test_replan_with_every_dish_locked_skips_claude(client, unlimited_token):
    plan = make_plan(client, unlimited_token)
    for meal in plan["meals"]:
        lock(client, unlimited_token, plan, meal)
    resp = client.post(
        f"/plans/{plan['id']}/replan", json={"tz": TZ}, headers=auth(unlimited_token)
    )
    drafter = FakeDrafter([new_bowls])
    run_plan_jobs(client, drafter)
    new = client.get(f"/plans/{resp.json()['id']}", headers=auth(unlimited_token)).json()
    assert new["status"] == "ready", new["error"]
    assert drafter.briefs == []
    assert set(recipe_names(new).values()) == set(recipe_names(plan).values())


def test_replan_only_on_unlimited_accounts(client, user_token):
    plan = make_plan(client, user_token)
    resp = client.post(f"/plans/{plan['id']}/replan", json={"tz": TZ}, headers=auth(user_token))
    assert resp.status_code == 429
    assert resp.json()["detail"]["resets_at"]


def test_replan_rules(client, unlimited_token):
    plan = make_plan(client, unlimited_token)
    url = f"/plans/{plan['id']}/replan"
    other = make_token(sub=uuid.uuid4())
    assert client.post(url, json={"tz": TZ}, headers=auth(other)).status_code == 404

    first = client.post(url, json={"tz": TZ}, headers=auth(unlimited_token))
    assert first.status_code == 202
    # While that one is being made, another re-plan points at it instead.
    second = client.post(url, json={"tz": TZ}, headers=auth(unlimited_token))
    assert second.status_code == 409
    assert second.json()["detail"]["pending_plan_id"] == first.json()["id"]
    # A pending plan can't be re-planned.
    pending_url = f"/plans/{first.json()['id']}/replan"
    assert (
        client.post(pending_url, json={"tz": TZ}, headers=auth(unlimited_token)).status_code == 409
    )


def test_current_plan_with_tz_skips_ended_plans(client, user_token):
    plan = make_plan(client, user_token)
    resp = client.get("/plans/current", params={"tz": TZ}, headers=auth(user_token))
    assert resp.json()["id"] == plan["id"]
    assert resp.json()["store_name"] == "Kroger, Main St"

    async def age_plan() -> None:
        async with client.sessionmaker() as session:
            row = await session.get(MealPlan, uuid.UUID(plan["id"]))
            await session.refresh(row, ["meals"])
            for meal in row.meals:
                meal.date = meal.date - timedelta(days=60)
            await session.commit()

    client.portal.call(age_plan)
    resp = client.get("/plans/current", params={"tz": TZ}, headers=auth(user_token))
    assert resp.status_code == 404
    # Without tz, the latest ready plan still comes back.
    assert client.get("/plans/current", headers=auth(user_token)).status_code == 200


def test_replan_pending_check_is_per_week(client, unlimited_token):
    """A newer pending plan for another week doesn't hide this week's pending re-plan."""
    plan = make_plan(client, unlimited_token)
    url = f"/plans/{plan['id']}/replan"
    first = client.post(url, json={"tz": TZ}, headers=auth(unlimited_token))
    assert first.status_code == 202

    async def move(plan_id: str, days: int) -> None:
        async with client.sessionmaker() as session:
            row = await session.get(MealPlan, uuid.UUID(plan_id))
            row.week_start = row.week_start + timedelta(days=days)
            await session.commit()

    # Park a newer pending plan in the next week. The user's latest pending plan is now not
    # for the source plan's week, but the first re-plan still is.
    client.portal.call(move, first.json()["id"], 7)
    other = client.post(url, json={"tz": TZ}, headers=auth(unlimited_token))
    assert other.status_code == 202
    client.portal.call(move, other.json()["id"], 7)
    client.portal.call(move, first.json()["id"], -7)
    blocked = client.post(url, json={"tz": TZ}, headers=auth(unlimited_token))
    assert blocked.status_code == 409
    assert blocked.json()["detail"]["pending_plan_id"] == first.json()["id"]


def test_current_plan_skips_an_ended_plan_for_an_older_current_one(client, unlimited_token):
    current = make_plan(client, unlimited_token)
    newer = client.post(
        f"/plans/{current['id']}/replan", json={"tz": TZ}, headers=auth(unlimited_token)
    ).json()
    run_plan_jobs(client)

    async def end_newer() -> None:
        async with client.sessionmaker() as session:
            row = await session.get(MealPlan, uuid.UUID(newer["id"]))
            await session.refresh(row, ["meals"])
            for meal in row.meals:
                meal.date = meal.date - timedelta(days=60)
            await session.commit()

    client.portal.call(end_newer)
    resp = client.get("/plans/current", params={"tz": TZ}, headers=auth(unlimited_token))
    assert resp.status_code == 200 and resp.json()["id"] == current["id"]


def test_a_failed_locked_meal_read_fails_the_replan(client, unlimited_token, monkeypatch):
    plan = make_plan(client, unlimited_token)
    pending = client.post(
        f"/plans/{plan['id']}/replan", json={"tz": TZ}, headers=auth(unlimited_token)
    ).json()

    async def broken(*args, **kwargs):
        raise RuntimeError("db down")

    monkeypatch.setattr("app.services.plan_generation._locked_meals", broken)
    run_plan_jobs(client)
    got = client.get(f"/plans/{pending['id']}", headers=auth(unlimited_token)).json()
    assert got["status"] == "failed" and got["error"]
    # The week isn't blocked: another re-plan is accepted.
    resp = client.post(
        f"/plans/{plan['id']}/replan", json={"tz": TZ}, headers=auth(unlimited_token)
    )
    assert resp.status_code == 202


def test_replan_with_edited_answers(client, unlimited_token):
    plan = make_plan(client, unlimited_token, preferences="spicy")
    # The plan carries its answers, so the flow can open with them filled in.
    assert plan["inputs"]["preferences"] == "spicy"
    assert plan["inputs"]["budget_cents"] == plan_body()["budget_cents"]
    assert "tz" not in plan["inputs"]

    answers = {k: v for k, v in plan["inputs"].items()} | {
        "budget_cents": 8000,
        "preferences": "no spice",
    }
    resp = client.post(
        f"/plans/{plan['id']}/replan",
        json={"tz": TZ, "answers": answers},
        headers=auth(unlimited_token),
    )
    assert resp.status_code == 202, resp.text
    new = resp.json()
    assert new["replan_of_id"] == plan["id"]
    assert new["budget_cents"] == 8000
    assert new["inputs"]["preferences"] == "no spice"
    assert new["week_start"] == plan["week_start"]

    # Someone else's scan can't ride along.
    run_plan_jobs(client)
    bad = answers | {"scan_ids": [str(uuid.uuid4())]}
    resp = client.post(
        f"/plans/{new['id']}/replan",
        json={"tz": TZ, "answers": bad},
        headers=auth(unlimited_token),
    )
    assert resp.status_code == 422


def age_plan(client, plan_id: str, by: timedelta) -> None:
    async def run():
        async with client.sessionmaker() as session:
            plan = await session.get(MealPlan, uuid.UUID(plan_id))
            plan.created_at -= by
            await session.commit()

    client.portal.call(run)


LOST = timedelta(seconds=Settings().plan_deadline_seconds) + plan_service.STALE_PLAN_GRACE


def test_a_lost_replan_fails_and_stops_blocking_the_week(client, unlimited_token):
    plan = make_plan(client, unlimited_token)
    url = f"/plans/{plan['id']}/replan"
    lost = client.post(url, json={"tz": TZ}, headers=auth(unlimited_token)).json()
    client.plan_queue.plan_ids.clear()  # The worker never ran it.

    # Still within its deadline: the app keeps waiting.
    age_plan(client, lost["id"], LOST - timedelta(minutes=1))
    read = client.get(f"/plans/{lost['id']}", headers=auth(unlimited_token)).json()
    assert read["status"] == "pending"

    # Past it: the app is told, and the user can re-plan again.
    age_plan(client, lost["id"], timedelta(minutes=2))
    read = client.get(f"/plans/{lost['id']}", headers=auth(unlimited_token)).json()
    assert read["status"] == "failed"
    assert read["error"] == plan_service.STALE_PLAN_ERROR
    again = client.post(url, json={"tz": TZ}, headers=auth(unlimited_token))
    assert again.status_code == 202, again.text


def test_a_lost_plan_frees_the_quota(client, user_token):
    lost = client.post("/plans", json=plan_body(), headers=auth(user_token)).json()
    client.plan_queue.plan_ids.clear()
    age_plan(client, lost["id"], LOST + timedelta(minutes=1))
    resp = client.post("/plans", json=plan_body(), headers=auth(user_token))
    assert resp.status_code == 202, resp.text


def test_a_job_that_ends_after_its_plan_was_failed_as_lost_saves_nothing(client, user_token):
    lost = client.post("/plans", json=plan_body(), headers=auth(user_token)).json()
    age_plan(client, lost["id"], LOST + timedelta(minutes=1))
    assert client.get(f"/plans/{lost['id']}", headers=auth(user_token)).json()["status"] == "failed"
    run_plan_jobs(client)  # The slow job finally runs.
    read = client.get(f"/plans/{lost['id']}", headers=auth(user_token)).json()
    assert read["status"] == "failed" and read["meals"] == []
