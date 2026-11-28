"""Queueing plan generation jobs.

With REDIS_URL set, jobs go to Redis and the arq worker (`app/worker.py`) runs them. Without
it, the API runs each job in its own process: fine for local dev, but a restart loses jobs.
"""

import asyncio
import logging
import uuid
from typing import Protocol

from arq import ArqRedis, create_pool
from arq.connections import RedisSettings

from app.config import Settings
from app.db import SessionLocal
from app.services.nutrition import NoNutritionSource, NutritionSource, UsdaNutrition
from app.services.plan_generation import PlanGenerator, run_plan_job
from app.services.price_refresh import refresh_if_stale
from app.services.recipe_ai import ClaudeRecipeDrafter

logger = logging.getLogger(__name__)

JOB_NAME = "generate_plan_job"


class PlanJobQueue(Protocol):
    async def enqueue(self, plan_id: uuid.UUID) -> None: ...


def nutrition_source(settings: Settings) -> NutritionSource:
    return UsdaNutrition(settings.usda_api_key) if settings.usda_api_key else NoNutritionSource()


def build_generator(settings: Settings, nutrition: NutritionSource) -> PlanGenerator:
    """A generator with its own Claude client, so token counts are per plan."""
    drafter = ClaudeRecipeDrafter(settings.anthropic_api_key, settings.anthropic_model)
    return PlanGenerator(
        drafter,
        nutrition,
        settings,
        refresh_prices=lambda session: refresh_if_stale(session, settings.bls_api_key),
    )


class ArqPlanJobQueue:
    def __init__(self, redis_url: str) -> None:
        self._settings = RedisSettings.from_dsn(redis_url)
        self._pool: ArqRedis | None = None

    async def enqueue(self, plan_id: uuid.UUID) -> None:
        if self._pool is None:
            self._pool = await create_pool(self._settings)
        # One job per plan, even if a request is retried.
        await self._pool.enqueue_job(JOB_NAME, str(plan_id), _job_id=f"plan:{plan_id}")


class InProcessPlanJobQueue:
    def __init__(self, settings: Settings) -> None:
        self._settings = settings
        self._nutrition = nutrition_source(settings)
        self._tasks: set[asyncio.Task] = set()

    async def enqueue(self, plan_id: uuid.UUID) -> None:
        task = asyncio.create_task(
            run_plan_job(
                SessionLocal, plan_id, lambda: build_generator(self._settings, self._nutrition)
            )
        )
        # Keep a reference so the task isn't garbage collected mid-run.
        self._tasks.add(task)
        task.add_done_callback(self._tasks.discard)


def plan_job_queue(settings: Settings) -> PlanJobQueue:
    if settings.redis_url:
        return ArqPlanJobQueue(settings.redis_url)
    logger.warning("REDIS_URL is not set; plan jobs run inside the API process")
    return InProcessPlanJobQueue(settings)
