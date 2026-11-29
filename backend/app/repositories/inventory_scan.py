import uuid
from collections.abc import Sequence

from sqlalchemy import select

from app.models.inventory_scan import InventoryScan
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
