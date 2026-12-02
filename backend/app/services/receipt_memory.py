"""Remembered receipt prices: what the user paid, kept for later plans at the same store.

When a scan finishes, its priced receipt lines are copied into `receipt_prices`. A plan reads
the lines from the last `RECEIPT_MEMORY` at the plan's store (matched by `stores.store_key`),
uses them as that store's prices, and compares them with BLS averages for the store factor
(see `pricing.store_factor`). The worker deletes older rows nightly (`prune_receipt_prices`);
reads skip them anyway, so a missed night changes nothing.
"""

import logging
import uuid
from collections.abc import Iterable, Mapping, Sequence
from datetime import UTC, datetime

from sqlalchemy.ext.asyncio import AsyncSession

from app.models.inventory_scan import Doubt, InventoryScan
from app.models.receipt_price import RECEIPT_MEMORY, SavedReceiptPrice
from app.repositories.receipt_price import ReceiptPriceRepository
from app.schemas.plan import InventoryItem
from app.services.kroger import size_grams
from app.services.pricing import ReceiptPrice, name_key, receipt_prices
from app.services.stores import store_key

logger = logging.getLogger(__name__)


def _size_unconfirmed(item: Mapping) -> bool:
    """A receipt line whose package size is still Claude's guess, asked about on A2."""
    return item.get("doubt") == Doubt.SIZE


async def save_scan_prices(session: AsyncSession, scan: InventoryScan) -> int:
    """Copy a finished scan's priced receipt lines into `receipt_prices`. The caller commits.

    Lines whose package size A2 still asks about wait for a plan to confirm them (see
    `confirmed_scan_items`), so a wrong guess never becomes a remembered price per gram.
    """
    prices = receipt_prices(i for i in scan.items or [] if not _size_unconfirmed(i))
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


def confirmed_scan_items(
    scans: Iterable[InventoryScan], inventory: Iterable[InventoryItem]
) -> list[tuple[InventoryScan, dict]]:
    """The scans' items as a plan prices them. A line whose size A2 asked about takes the
    amount the user confirmed there (in the plan's inventory) as its package size; one they
    didn't confirm, or confirmed without a weight, is left out."""
    confirmed: dict[str, float] = {}
    for inv in inventory:
        if inv.quantity and inv.unit:
            grams = size_grams(f"{inv.quantity:g} {inv.unit}")
            if grams:
                confirmed[name_key(inv.name)] = grams
    items: list[tuple[InventoryScan, dict]] = []
    for scan in scans:
        for item in scan.items or []:
            if not _size_unconfirmed(item):
                items.append((scan, item))
                continue
            grams = confirmed.get(name_key(item.get("name", "")))
            if grams:
                count = item.get("package_count") or 1
                items.append((scan, {**item, "package_grams": max(1, round(grams / count))}))
    return items


async def save_confirmed_prices(
    session: AsyncSession,
    user_id: uuid.UUID,
    items: Sequence[tuple[InventoryScan, dict]],
    store_name: str,
) -> int:
    """Remember the receipt lines whose size the user confirmed on A2 (from
    `confirmed_scan_items`), once per scan and food. Commits, like `remembered_prices`."""
    sized = [(scan, item) for scan, item in items if _size_unconfirmed(item)]
    if not sized:
        return 0
    repo = ReceiptPriceRepository(session)
    saved = await repo.name_keys_for_scans(user_id, {scan.id for scan, _ in sized})
    rows = []
    for scan, item in sized:
        for name, price in receipt_prices([item]).items():
            if (scan.id, name[:100]) in saved:
                continue
            saved.add((scan.id, name[:100]))
            rows.append(
                SavedReceiptPrice(
                    user_id=user_id,
                    scan_id=scan.id,
                    # A receipt whose store couldn't be read counts as the plan's store.
                    store_key=store_key(scan.store_name) or store_key(store_name),
                    name_key=name[:100],
                    price_key=price.price_key,
                    package_grams=price.grams,
                    price_cents=price.price_cents,
                    label=price.label[:32],
                    bought_at=scan.created_at or datetime.now(UTC),
                )
            )
    if rows:
        await repo.add_all(rows)
        await session.commit()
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
