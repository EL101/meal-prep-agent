from datetime import datetime

from sqlalchemy import func, select

from app.models.grocery_price import GroceryPrice
from app.repositories.base import BaseRepository


class GroceryPriceRepository(BaseRepository[GroceryPrice]):
    model = GroceryPrice

    async def unit_prices(self) -> dict[str, int]:
        """Catalog key -> latest BLS unit price in cents, for every item fetched so far."""
        result = await self.session.execute(select(GroceryPrice.key, GroceryPrice.unit_price_cents))
        return {key: cents for key, cents in result.all()}

    async def last_fetched_at(self) -> datetime | None:
        result = await self.session.execute(select(func.max(GroceryPrice.fetched_at)))
        return result.scalar_one_or_none()

    async def save(
        self, key: str, series_id: str, unit_price_cents: int, period: str, now: datetime
    ) -> None:
        row = await self.get(key)
        if row is None:
            self.session.add(
                GroceryPrice(
                    key=key,
                    series_id=series_id,
                    unit_price_cents=unit_price_cents,
                    period=period,
                    fetched_at=now,
                )
            )
        else:
            row.series_id = series_id
            row.unit_price_cents = unit_price_cents
            row.period = period
            row.fetched_at = now
