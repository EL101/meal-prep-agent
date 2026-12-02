"""Queueing background jobs: plan generation, and reading kitchen scan photos.

With REDIS_URL set, jobs go to Redis and the arq worker (`app/worker.py`) runs them. Without
it, the API runs each job in its own process: fine for local dev, but a restart loses jobs.
"""

import asyncio
import logging
import uuid
from functools import lru_cache
from typing import Protocol

from arq import ArqRedis, create_pool
from arq.connections import RedisSettings

from app.config import Settings
from app.db import SessionLocal
from app.services.kitchen_ai import ClaudeKitchenReader
from app.services.kroger import kroger_client
from app.services.nutrition import (
    MatchedNutrition,
    NoNutritionSource,
    NutritionSource,
    UsdaNutrition,
)
from app.services.nutrition_ai import ClaudeNutritionMatcher
from app.services.package_sizes import BarcodePackageSizes
from app.services.photo_storage import SupabasePhotoStorage
from app.services.plan_generation import PlanGenerator, run_plan_job
from app.services.price_refresh import refresh_if_stale
from app.services.recipe_ai import ClaudeRecipeDrafter, PlanGenerationError
from app.services.scan import run_scan_job

logger = logging.getLogger(__name__)

JOB_NAME = "generate_plan_job"
SCAN_JOB_NAME = "scan_kitchen_job"


class PlanJobQueue(Protocol):
    async def enqueue(self, plan_id: uuid.UUID) -> None: ...

    async def enqueue_scan(self, scan_id: uuid.UUID) -> None: ...


def nutrition_source(settings: Settings) -> NutritionSource:
    if not settings.usda_api_key or not settings.anthropic_api_key:
        return NoNutritionSource()
    return MatchedNutrition(
        UsdaNutrition(settings.usda_api_key),
        ClaudeNutritionMatcher(settings.anthropic_api_key, settings.anthropic_fast_model),
    )


def build_generator(settings: Settings, nutrition: NutritionSource) -> PlanGenerator:
    """A generator with its own Claude client, so token counts are per plan."""
    drafter = ClaudeRecipeDrafter(
        settings.anthropic_api_key,
        settings.anthropic_model,
        fast_model=settings.anthropic_fast_model,
    )
    return PlanGenerator(
        drafter,
        nutrition,
        settings,
        refresh_prices=lambda session: refresh_if_stale(session, settings.bls_api_key),
        kroger=kroger_client(settings),
    )


class _NoDrafter:
    """The drafter for swaps, which price and solve with no Claude call."""

    input_tokens = 0
    output_tokens = 0

    async def analyze(self, *args, **kwargs):
        raise PlanGenerationError("Swaps don't call Claude.")

    async def draft(self, *args, **kwargs):
        raise PlanGenerationError("Swaps don't call Claude.")


def build_pricer(settings: Settings) -> PlanGenerator:
    """A generator that only re-prices and re-solves chosen dishes (`PlanGenerator.reprice`)."""
    return PlanGenerator(
        _NoDrafter(), NoNutritionSource(), settings, kroger=kroger_client(settings)
    )


def build_kitchen_reader(settings: Settings) -> ClaudeKitchenReader:
    """A reader with its own Claude client, so token counts are per scan."""
    return ClaudeKitchenReader(settings.anthropic_api_key, settings.anthropic_model)


@lru_cache
def package_sizes(usda_api_key: str) -> BarcodePackageSizes:
    """One per process, so its cache of looked-up barcodes outlives a scan."""
    return BarcodePackageSizes(usda_api_key)


async def scan_job(settings: Settings, scan_id: uuid.UUID) -> None:
    await run_scan_job(
        SessionLocal,
        scan_id,
        lambda: build_kitchen_reader(settings),
        lambda: SupabasePhotoStorage(settings),
        settings,
        package_sizes(settings.usda_api_key),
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

    async def enqueue_scan(self, scan_id: uuid.UUID) -> None:
        if self._pool is None:
            self._pool = await create_pool(self._settings)
        await self._pool.enqueue_job(SCAN_JOB_NAME, str(scan_id), _job_id=f"scan:{scan_id}")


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
        self._keep(task)

    async def enqueue_scan(self, scan_id: uuid.UUID) -> None:
        self._keep(asyncio.create_task(scan_job(self._settings, scan_id)))

    def _keep(self, task: asyncio.Task) -> None:
        # Keep a reference so the task isn't garbage collected mid-run.
        self._tasks.add(task)
        task.add_done_callback(self._tasks.discard)


def plan_job_queue(settings: Settings) -> PlanJobQueue:
    if settings.redis_url:
        return ArqPlanJobQueue(settings.redis_url)
    logger.warning("REDIS_URL is not set; plan jobs run inside the API process")
    return InProcessPlanJobQueue(settings)
