"""The arq worker: generates plans and reads kitchen scans. On a schedule it also expires
scans whose job was lost, and prunes old receipt prices.

Run it with `uv run arq app.worker.WorkerSettings`.
"""

import logging
import uuid
from typing import ClassVar

from arq import cron
from arq.connections import RedisSettings

from app.config import get_settings
from app.db import SessionLocal
from app.services.photo_storage import StorageError, SupabasePhotoStorage
from app.services.plan_generation import run_plan_job
from app.services.plan_jobs import build_generator, nutrition_source, scan_job
from app.services.receipt_memory import prune_receipt_prices
from app.services.scan import expire_stale_scans

logging.basicConfig(level=logging.INFO)


async def startup(ctx: dict) -> None:
    # Shared across jobs, so USDA lookups are cached for the life of the worker.
    ctx["nutrition"] = nutrition_source(get_settings())


async def generate_plan_job(ctx: dict, plan_id: str) -> None:
    settings = get_settings()
    await run_plan_job(
        SessionLocal, uuid.UUID(plan_id), lambda: build_generator(settings, ctx["nutrition"])
    )


async def scan_kitchen_job(ctx: dict, scan_id: str) -> None:
    await scan_job(get_settings(), uuid.UUID(scan_id))


async def prune_receipt_prices_job(ctx: dict) -> int:
    async with SessionLocal() as session:
        return await prune_receipt_prices(session)


async def expire_stale_scans_job(ctx: dict) -> int:
    try:
        storage = SupabasePhotoStorage(get_settings())
    except StorageError:
        return 0  # No photo storage, so no scans either.
    async with SessionLocal() as session:
        return await expire_stale_scans(session, storage)


class WorkerSettings:
    functions: ClassVar = [generate_plan_job, scan_kitchen_job]
    # 08:15 UTC is the middle of the night across the US. Plans already skip rows older than
    # 60 days, so this only keeps the table small.
    cron_jobs: ClassVar = [
        cron(prune_receipt_prices_job, hour=8, minute=15, run_at_startup=False, unique=True),
        # Hourly, so a lost scan's photos don't outlive it by much.
        cron(expire_stale_scans_job, minute=20, run_at_startup=False, unique=True),
    ]
    on_startup = startup
    redis_settings = RedisSettings.from_dsn(get_settings().redis_url or "redis://localhost:6379")
    # Claude plus solving takes 20 to 60 seconds, and reading photos about as long. Each job's
    # own deadline ends it first and marks it failed; the extra minute is for saving that, so
    # this cancel never fires. arq has one timeout for every job, so it covers the longer one.
    job_timeout = (
        max(get_settings().plan_deadline_seconds, get_settings().scan_deadline_seconds) + 60
    )
    max_jobs = 4
