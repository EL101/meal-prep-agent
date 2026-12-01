"""Remembered receipt prices: what the user paid, kept for later plans at the same store.

When a scan finishes, its priced receipt lines are copied into `receipt_prices`. A plan reads
the lines from the last `RECEIPT_MEMORY` at the plan's store (matched by `stores.store_key`),
uses them as that store's prices, and compares them with BLS averages for the store factor
(see `pricing.store_factor`). The worker deletes older rows nightly (`prune_receipt_prices`);
reads skip them anyway, so a missed night changes nothing.
"""

import logging
import uuid
from collections.abc import Iterable, Sequence
from datetime import UTC, datetime

from sqlalchemy.ext.asyncio import AsyncSession

from app.models.inventory_scan import InventoryScan
from app.models.receipt_price import RECEIPT_MEMORY, SavedReceiptPrice
from app.repositories.receipt_price import ReceiptPriceRepository
from app.services.pricing import ReceiptPrice, receipt_prices
from app.services.stores import store_key

logger = logging.getLogger(__name__)


async def save_scan_prices(session: AsyncSession, scan: InventoryScan) -> int:
    """Copy a finished scan's priced receipt lines into `receipt_prices`. The caller commits."""
    prices = receipt_prices(scan.items or [])
    key = store_key(scan.store_name)
    bought_at = scan.created_at or datetime.now(UTC)
    rows = [
        SavedReceiptPrice(
            user_id=scan.user_id,
            scan_id=scan.id,
            store_key=key,
            name_key=name[:100],
            price_key=price.price_key,
            package_grams=price.grams,
            price_cents=price.price_cents,
            label=price.label[:32],
            bought_at=bought_at,
        )
        for name, price in prices.items()
    ]
    if rows:
        await ReceiptPriceRepository(session).add_all(rows)
    return len(rows)


async def remembered_prices(
    session: AsyncSession,
    user_id: uuid.UUID,
    store_name: str,
    scan_ids: Sequence[uuid.UUID] = (),
    now: datetime | None = None,
) -> list[SavedReceiptPrice]:
    """The user's receipt lines from the last 60 days at this store, oldest first.

    Receipts in `scan_ids` whose store couldn't be read count as this store from now on, since
    the user is planning with them for it. Commits that, so the plan job's later rollbacks
    can't undo it.
    """
    repo = ReceiptPriceRepository(session)
    key = store_key(store_name)
    if not key:
        return []
    await repo.fill_store(scan_ids, user_id, key)
    await session.commit()
    since = (now or datetime.now(UTC)) - RECEIPT_MEMORY
    return await repo.recent_at_store(user_id, key, since)


def as_price(row: SavedReceiptPrice) -> ReceiptPrice:
    return ReceiptPrice(
        grams=row.package_grams,
        price_cents=row.price_cents,
        label=row.label,
        price_key=row.price_key,
    )


def as_prices(rows: Iterable[SavedReceiptPrice]) -> dict[str, ReceiptPrice]:
    """Rows (oldest first) keyed by name_key, the latest purchase of each food winning."""
    return {row.name_key: as_price(row) for row in rows}


async def prune_receipt_prices(session: AsyncSession, now: datetime | None = None) -> int:
    """Delete receipt lines older than 60 days. Run nightly by the worker."""
    cutoff = (now or datetime.now(UTC)) - RECEIPT_MEMORY
    deleted = await ReceiptPriceRepository(session).delete_bought_before(cutoff)
    await session.commit()
    logger.info("pruned %d receipt prices bought before %s", deleted, cutoff.date())
    return deleted
