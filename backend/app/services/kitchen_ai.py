"""The Claude call that reads kitchen photos: receipts and fridge or pantry shots.

Claude lists what it sees and says which items it isn't sure about; the user confirms,
rejects or edits each one on A2 before anything reaches a plan. Receipt lines also carry what
was paid, which the plan job uses as that store's price (see `pricing.receipt_packages`).
"""

import base64
import logging
from dataclasses import dataclass
from typing import Protocol

import anthropic
from pydantic import BaseModel, Field

from app.models.inventory_scan import Doubt, PhotoKind
from app.services.pricing import bls_catalog

logger = logging.getLogger(__name__)


class ScanError(Exception):
    """A scan can't finish. The message is shown to the user on A2."""


# Structured output. No numeric constraints here (the API doesn't enforce them); code
# validates the values instead.


class ScannedItem(BaseModel):
    name: str = Field(
        description="Plain grocery name a shopper would say, e.g. 'chicken thighs', 'milk, 2%'"
    )
    quantity: float | None = Field(description="How many or how much, if you can tell")
    unit: str | None = Field(
        description="Unit for the quantity, e.g. 'lb', 'oz', 'bag', 'jar', 'gallon'; null for a count"
    )
    sure: bool = Field(
        description="False when the item is partly hidden, blurry, or could be something else"
    )
    doubt: Doubt | None = Field(
        description="Only when sure is false, what you're unsure of: 'presence' (it may not "
        "be there), 'identity' (it's one of a few foods), 'amount' (it's there, the amount "
        "is a guess). Null when sure is true"
    )
    alternatives: list[str] | None = Field(
        description="Only when doubt is 'identity': the 2 or 3 foods it could be, most likely "
        "first, each a plain grocery name. Null otherwise"
    )
    note: str = Field(
        description="Short detail to help the user check it, e.g. 'in the crisper drawer', "
        "'1 jar, opened'. Empty if none"
    )
    photo: int = Field(description="The 1-based number of the photo this item is in")
    price_cents: int | None = Field(
        description="Receipt items only: the line total paid in cents, after line discounts"
    )
    package_count: float | None = Field(
        description="Receipt items only: how many packages that line total paid for"
    )
    package_grams: float | None = Field(
        description="Receipt items only: estimated weight of ONE package in grams"
    )
    price_key: str | None = Field(
        description="Receipt items only: the price catalog key this item is, if it is one; else null"
    )
    upc: str | None = Field(
        description="Receipt items only: the item code (UPC) printed on the line, digits only, "
        "exactly as printed, leading zeros included; null if the line has none or it's unreadable"
    )


class KitchenScanResult(BaseModel):
    items: list[ScannedItem]
    store_name: str | None = Field(
        description="The store or chain printed on a receipt, without its store number or "
        "address, e.g. 'Trader Joe's'; else null"
    )


@dataclass(frozen=True)
class ScanPhoto:
    kind: PhotoKind
    content_type: str
    data: bytes


class KitchenReader(Protocol):
    input_tokens: int
    output_tokens: int

    async def read(self, photos: list[ScanPhoto]) -> KitchenScanResult: ...


_SYSTEM = """You read photos of a person's groceries for a weekly meal-prep planner. Photos \
are grocery receipts or shots of a fridge, freezer or pantry. List the food items so the \
planner can use what's already in the kitchen.

- One entry per distinct food. Merge the same food seen in several photos (a receipt and the \
fridge) into one entry, keeping the receipt's price.
- Use plain names a shopper would say, not receipt abbreviations or brands: "KRO GRD BF 80%" \
is "ground beef, 80% lean".
- Skip things that aren't food or drink (bags, bottle deposits, tax, totals, coupons, paper \
towels, soap).
- Set sure to false for anything partly hidden, blurry, ambiguous, or a guess from packaging; \
the user will confirm those. Receipt lines you can read clearly are sure.
- For each unsure item, set doubt to the one question the user should answer. 'identity' when \
it could be one of a few foods: name is the most likely one and alternatives lists 2 or 3 \
options, that one first. 'amount' when the food is clearly there but the quantity is a guess. \
'presence' otherwise. Never write a choice or a question into name ("salsa or marinara", \
"salsa/marinara", "salsa?"); use alternatives instead.
- quantity and unit: what's there now. For a fridge, estimate ("about half a block"). For a \
receipt, what was bought.
- Prices only come from receipts: price_cents is the line total in cents, package_count how \
many packages it paid for, package_grams your estimate of one package's weight. Leave all three \
null for fridge and pantry items.
- upc: many receipts print each item's code (UPC), usually 10 to 13 digits beside the name. \
Copy it digit for digit, leading zeros included, so the planner can look up the package size. \
Null when the line has none or a digit is unreadable; never guess digits. Don't use the \
short produce codes (4 or 5 digits).
- doubt is never 'size'.
- price_key: for a receipt item that is one of the price catalog items below, its key (plain \
"BANANAS" is bananas; "chicken breast, boneless" is chicken_breast; organic or flavored \
versions are not). Null otherwise, and for fridge and pantry items.
- Never invent items you can't see.

Price catalog (key: item):
"""


class ClaudeKitchenReader:
    def __init__(self, api_key: str, model: str, client: anthropic.AsyncAnthropic | None = None):
        if not api_key and client is None:
            raise ScanError("Photo scanning isn't set up yet (no Anthropic key).")
        self._client = client or anthropic.AsyncAnthropic(api_key=api_key)
        self._model = model
        self.input_tokens = 0
        self.output_tokens = 0

    async def read(self, photos: list[ScanPhoto]) -> KitchenScanResult:
        content: list[dict] = []
        for n, photo in enumerate(photos, start=1):
            label = "grocery receipt" if photo.kind == PhotoKind.RECEIPT else "fridge or pantry"
            content.append({"type": "text", "text": f"Photo {n} ({label}):"})
            content.append(
                {
                    "type": "image",
                    "source": {
                        "type": "base64",
                        "media_type": photo.content_type,
                        "data": base64.standard_b64encode(photo.data).decode("ascii"),
                    },
                }
            )
        content.append({"type": "text", "text": "List the food items in these photos."})
        try:
            response = await self._client.beta.messages.parse(
                model=self._model,
                max_tokens=16000,
                system=_SYSTEM + "\n".join(bls_catalog()),
                messages=[{"role": "user", "content": content}],
                output_format=KitchenScanResult,
                thinking={"type": "adaptive"},
                output_config={"effort": "medium"},
                # On a policy decline, the API retries the request on a fallback model.
                betas=["server-side-fallback-2026-07-01"],
                fallbacks="default",
            )
        except anthropic.APIError as e:
            logger.exception("Claude scan call failed")
            raise ScanError("Couldn't read your photos right now. Try again.") from e
        self.input_tokens += response.usage.input_tokens
        self.output_tokens += response.usage.output_tokens
        if response.stop_reason == "refusal" or response.parsed_output is None:
            logger.error("Claude returned no usable scan: %s", response.stop_reason)
            raise ScanError("Couldn't read these photos. Try clearer ones, or skip this step.")
        return response.parsed_output
