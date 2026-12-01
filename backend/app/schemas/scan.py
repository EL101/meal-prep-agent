"""Response models for kitchen scans (A1 and A2) and Kroger store search (A3)."""

import uuid
from datetime import datetime
from typing import Literal

from pydantic import BaseModel, ConfigDict, Field


class ScanPhotoRead(BaseModel):
    kind: str


class ScanItemRead(BaseModel):
    """One thing Claude found. `sure` is false for the "Not sure about these" list on A2."""

    name: str
    quantity: float | None
    unit: str | None
    sure: bool
    # For an unsure item, the question A2 asks: "presence" (have it or not), "identity" (which
    # of `alternatives` it is) or "amount" (how much). Null for sure items and older scans.
    doubt: Literal["presence", "identity", "amount"] | None = None
    alternatives: list[str] | None = None
    note: str
    # "receipt" or "fridge": the kind of photo it was found in.
    source: str
    # What the receipt says was paid for the line, when it came from a receipt.
    price_cents: int | None = None


class ScanRead(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: uuid.UUID
    status: str
    photos: list[ScanPhotoRead]
    items: list[ScanItemRead]
    store_name: str | None
    error: str | None
    created_at: datetime


class KrogerStoreRead(BaseModel):
    location_id: str
    name: str
    chain: str
    address: str


class KrogerStoresRead(BaseModel):
    stores: list[KrogerStoreRead] = Field(default_factory=list)


class StoreSuggestionRead(BaseModel):
    name: str
    # Plans there can use the user's receipt prices from the last 60 days.
    has_receipt_prices: bool


class StoreSuggestionsRead(BaseModel):
    stores: list[StoreSuggestionRead] = Field(default_factory=list)
