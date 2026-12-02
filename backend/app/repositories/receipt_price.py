import uuid
from collections.abc import Iterable, Sequence
from datetime import datetime

from sqlalchemy import delete, select, update

from app.models.receipt_price import SavedReceiptPrice
from app.repositories.base import BaseRepository


class ReceiptPriceRepository(BaseRepository[SavedReceiptPrice]):
    model = SavedReceiptPrice

    async def add_all(self, rows: Sequence[SavedReceiptPrice]) -> None:
        self.session.add_all(rows)
        await self.session.flush()

    async def recent_at_store(
        self, user_id: uuid.UUID, store_key: str, since: datetime
    ) -> list[SavedReceiptPrice]:
        """The user's prices at the store bought after `since`, oldest first."""
        if not store_key:
            return []
        result = await self.session.execute(
            select(SavedReceiptPrice)
            .where(
                SavedReceiptPrice.user_id == user_id,
                SavedReceiptPrice.store_key == store_key,
                SavedReceiptPrice.bought_at > since,
            )
            .order_by(SavedReceiptPrice.bought_at, SavedReceiptPrice.id)
        )
        return list(result.scalars())

    async def fill_store(
        self, scan_ids: Sequence[uuid.UUID], user_id: uuid.UUID, store_key: str
    ) -> None:
        """Give the scans' rows with an unread store the store their plan was for."""
        if not scan_ids or not store_key:
            return
        await self.session.execute(
            update(SavedReceiptPrice)
            .where(
                SavedReceiptPrice.scan_id.in_(list(scan_ids)),
                SavedReceiptPrice.user_id == user_id,
                SavedReceiptPrice.store_key == "",
            )
            .values(store_key=store_key)
        )

    async def name_keys_for_scans(
        self, user_id: uuid.UUID, scan_ids: Iterable[uuid.UUID]
    ) -> set[tuple[uuid.UUID, str]]:
        """(scan_id, name_key) of the rows already saved from these scans."""
        ids = list(scan_ids)
        if not ids:
            return set()
        result = await self.session.execute(
            select(SavedReceiptPrice.scan_id, SavedReceiptPrice.name_key).where(
                SavedReceiptPrice.user_id == user_id, SavedReceiptPrice.scan_id.in_(ids)
            )
        )
        return {(scan_id, name) for scan_id, name in result.all()}

    async def delete_bought_before(self, cutoff: datetime) -> int:
        result = await self.session.execute(
            delete(SavedReceiptPrice).where(SavedReceiptPrice.bought_at < cutoff)
        )
        return result.rowcount or 0

    async def store_keys_since(self, user_id: uuid.UUID, since: datetime) -> set[str]:
        result = await self.session.execute(
            select(SavedReceiptPrice.store_key)
            .where(SavedReceiptPrice.user_id == user_id, SavedReceiptPrice.bought_at > since)
            .distinct()
        )
        return {key for key in result.scalars() if key}
