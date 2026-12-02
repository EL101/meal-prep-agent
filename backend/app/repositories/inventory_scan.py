import uuid
from collections.abc import Sequence
from datetime import datetime

from sqlalchemy import func, select

from app.models.inventory_scan import InventoryScan, ScanStatus
from app.repositories.base import BaseRepository


class InventoryScanRepository(BaseRepository[InventoryScan]):
    model = InventoryScan

    async def get_for_user(self, scan_id: uuid.UUID, user_id: uuid.UUID) -> InventoryScan | None:
        result = await self.session.execute(
            select(InventoryScan)
            .where(InventoryScan.id == scan_id, InventoryScan.user_id == user_id)
            .execution_options(populate_existing=True)
        )
        return result.scalar_one_or_none()

    async def get_pending_for_update(self, scan_id: uuid.UUID) -> InventoryScan | None:
        """The scan if it's still pending, locked until commit so a second run of its job waits
        and then sees it finished."""
        result = await self.session.execute(
            select(InventoryScan)
            .where(InventoryScan.id == scan_id, InventoryScan.status == ScanStatus.PENDING)
            .with_for_update()
            .execution_options(populate_existing=True)
        )
        return result.scalar_one_or_none()

    async def pending_created_before(self, cutoff: datetime) -> list[InventoryScan]:
        """Scans still pending since before `cutoff`, whose job was lost. Locked until commit."""
        result = await self.session.execute(
            select(InventoryScan)
            .where(InventoryScan.status == ScanStatus.PENDING, InventoryScan.created_at < cutoff)
            .with_for_update(skip_locked=True)
        )
        return list(result.scalars())

    async def many_for_user(
        self, scan_ids: Sequence[uuid.UUID], user_id: uuid.UUID
    ) -> list[InventoryScan]:
        if not scan_ids:
            return []
        result = await self.session.execute(
            select(InventoryScan).where(
                InventoryScan.id.in_(list(scan_ids)), InventoryScan.user_id == user_id
            )
        )
        return list(result.scalars())

    async def photo_paths_for_user(self, user_id: uuid.UUID) -> list[str]:
        """Every stored photo of the user's scans, so deleting the account can remove them."""
        result = await self.session.execute(
            select(InventoryScan.photos).where(InventoryScan.user_id == user_id)
        )
        return [p["path"] for photos in result.scalars() for p in photos or [] if p.get("path")]

    async def recent_store_names(self, user_id: uuid.UUID, limit: int = 20) -> list[str]:
        """Stores printed on the user's receipts, most recently scanned first."""
        latest = func.max(InventoryScan.created_at)
        result = await self.session.execute(
            select(InventoryScan.store_name)
            .where(InventoryScan.user_id == user_id, InventoryScan.store_name.is_not(None))
            .group_by(InventoryScan.store_name)
            .order_by(latest.desc())
            .limit(limit)
        )
        return [name for name in result.scalars() if name]
