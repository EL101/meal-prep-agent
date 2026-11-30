import uuid
from datetime import UTC, datetime, timedelta

from sqlalchemy import DateTime, ForeignKey, Index, Integer, String
from sqlalchemy.orm import Mapped, mapped_column

from app.db import Base

# How long a receipt price is used for. Plans skip older rows; the worker deletes them nightly.
RECEIPT_MEMORY = timedelta(days=60)


class SavedReceiptPrice(Base):
    """One priced line from a receipt the user scanned, remembered for later plans.

    Plans at the same store (matched by `store_key`, see app/services/stores.py) use these
    prices for up to `RECEIPT_MEMORY` (60 days) after `bought_at`, and use them to work out how
    that store's prices compare with the BLS averages. A nightly worker job deletes older rows.
    The scan's `items` JSON stays the record of what Claude read; this is the queryable copy.
    """

    __tablename__ = "receipt_prices"
    __table_args__ = (
        Index("ix_receipt_prices_user_store_bought", "user_id", "store_key", "bought_at"),
    )

    id: Mapped[uuid.UUID] = mapped_column(primary_key=True, default=uuid.uuid4)
    user_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("users.id", ondelete="CASCADE"))
    scan_id: Mapped[uuid.UUID] = mapped_column(
        ForeignKey("inventory_scans.id", ondelete="CASCADE"), index=True
    )
    # "" when the receipt's store couldn't be read; the first plan that uses the scan fills it.
    store_key: Mapped[str] = mapped_column(String(100))
    # The item name as matched against ingredients (`pricing.name_key`).
    name_key: Mapped[str] = mapped_column(String(100))
    # The BLS catalog item it is, if any, so the store can be compared with BLS averages.
    price_key: Mapped[str | None] = mapped_column(String(64))
    # One package: its weight, what it cost, and how it's sold.
    package_grams: Mapped[int] = mapped_column(Integer)
    price_cents: Mapped[int] = mapped_column(Integer)
    label: Mapped[str] = mapped_column(String(32))
    # When the receipt was scanned (receipts don't reliably show a readable date).
    bought_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), default=lambda: datetime.now(UTC), index=True
    )
