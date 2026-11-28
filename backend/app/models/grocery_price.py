from datetime import UTC, datetime

from sqlalchemy import DateTime, Integer, String
from sqlalchemy.orm import Mapped, mapped_column

from app.db import Base


class GroceryPrice(Base):
    """The latest BLS average price for one catalog item (see app/data/bls_prices.json)."""

    __tablename__ = "grocery_prices"

    # The catalog key, e.g. "white_rice".
    key: Mapped[str] = mapped_column(String(64), primary_key=True)
    series_id: Mapped[str] = mapped_column(String(32))
    # Price per BLS unit (per lb, dozen or gallon), in cents.
    unit_price_cents: Mapped[int] = mapped_column(Integer)
    # The month the price is for, e.g. "2026-10".
    period: Mapped[str] = mapped_column(String(7))
    fetched_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), default=lambda: datetime.now(UTC)
    )
