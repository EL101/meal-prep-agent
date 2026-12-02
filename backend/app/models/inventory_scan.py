import uuid
from datetime import UTC, datetime
from enum import StrEnum
from typing import Any

from sqlalchemy import JSON, DateTime, ForeignKey, Integer, String, Text, func
from sqlalchemy.orm import Mapped, mapped_column

from app.db import Base


class ScanStatus(StrEnum):
    PENDING = "pending"
    READY = "ready"
    FAILED = "failed"


class PhotoKind(StrEnum):
    RECEIPT = "receipt"
    FRIDGE = "fridge"


class Doubt(StrEnum):
    """What Claude is unsure of about an item, so A2 knows which question to ask."""

    PRESENCE = "presence"  # It may not be there: Have it / Don't have it.
    IDENTITY = "identity"  # It's one of a few foods: a chip per option, or Neither.
    AMOUNT = "amount"  # It's there, the amount is a guess: a quantity stepper.
    # A receipt line whose package size is a guess (its barcode found no size): "Rice, about
    # 5 lb?" with a stepper. Set by the scan job (see package_sizes), never by Claude.
    SIZE = "size"


class InventoryScan(Base):
    """Up to 5 receipt or fridge photos from A1, and the items Claude read from them (A2).

    The user confirms, rejects or edits the items on A2; the confirmed ones ride in the plan
    request's `inventory`, and the plan request names this scan in `scan_ids` so the plan job
    can use its receipt prices.
    """

    __tablename__ = "inventory_scans"

    id: Mapped[uuid.UUID] = mapped_column(primary_key=True, default=uuid.uuid4)
    user_id: Mapped[uuid.UUID] = mapped_column(
        ForeignKey("users.id", ondelete="CASCADE"), index=True
    )
    status: Mapped[str] = mapped_column(String(16), default=ScanStatus.PENDING)
    # [{"path": "<user>/<scan>/1.jpg", "kind": "receipt", "content_type": "image/jpeg"}, ...]
    # Paths are in the `kitchen_photos_bucket` Supabase Storage bucket.
    photos: Mapped[list[dict[str, Any]]] = mapped_column(JSON)
    # What Claude found, as `ScannedItem` dicts (see app/services/kitchen_ai.py).
    items: Mapped[list[dict[str, Any]]] = mapped_column(JSON, default=list, server_default="[]")
    # The store printed on a receipt, if any.
    store_name: Mapped[str | None] = mapped_column(String(200))
    error: Mapped[str | None] = mapped_column(Text)
    claude_input_tokens: Mapped[int | None] = mapped_column(Integer)
    claude_output_tokens: Mapped[int | None] = mapped_column(Integer)
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), default=lambda: datetime.now(UTC), server_default=func.now()
    )
