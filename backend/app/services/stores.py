"""Store names: matching a typed store to the store printed on a receipt, and A3's suggestions.

There's no free API that lists every grocery store, so stores are matched by chain rather than
by location. Chains mostly price the same within a region, and a user who types "Trader Joes"
on A3 means the same store as a receipt headed "TRADER JOE'S #552 BROOKLYN NY". Both go through
`store_key`, which gives "trader joes" for each.
"""

import re
import unicodedata
import uuid
from dataclasses import dataclass
from datetime import UTC, datetime

from sqlalchemy.ext.asyncio import AsyncSession

from app.models.receipt_price import RECEIPT_MEMORY
from app.repositories.inventory_scan import InventoryScanRepository
from app.repositories.receipt_price import ReceiptPriceRepository

# (display name, key, other ways the name is printed or typed). A name matches a chain when it
# starts with the key or one of these, after normalizing.
COMMON_CHAINS: list[tuple[str, str, tuple[str, ...]]] = [
    ("Walmart", "walmart", ("wal mart", "wm supercenter", "wm neighborhood")),
    ("Kroger", "kroger", ()),
    ("Costco", "costco", ()),
    ("Target", "target", ()),
    ("Aldi", "aldi", ()),
    ("Trader Joe's", "trader joes", ("trader joe",)),
    ("Whole Foods", "whole foods", ("wholefds", "whole fds")),
    ("Publix", "publix", ()),
    ("Safeway", "safeway", ()),
    ("H-E-B", "heb", ("h e b",)),
    ("Albertsons", "albertsons", ("albertson",)),
    ("Meijer", "meijer", ()),
    ("Wegmans", "wegmans", ()),
    ("Food Lion", "food lion", ()),
    ("Stop & Shop", "stop and shop", ("stop shop",)),
    ("Giant Eagle", "giant eagle", ()),
    ("Giant", "giant", ()),
    ("ShopRite", "shoprite", ("shop rite",)),
    ("Sprouts", "sprouts", ()),
    ("Lidl", "lidl", ()),
    ("Sam's Club", "sams club", ("sam s club",)),
    ("Hy-Vee", "hy vee", ("hyvee",)),
    ("Winn-Dixie", "winn dixie", ()),
    ("Ralphs", "ralphs", ()),
    ("Fred Meyer", "fred meyer", ()),
    ("King Soopers", "king soopers", ()),
    ("Harris Teeter", "harris teeter", ()),
    ("Food 4 Less", "food 4 less", ("food4less",)),
]

# Words that say what kind of store it is, not which one.
_FILLER = {
    "store", "stores", "supercenter", "supermarket", "superstore", "market", "markets",
    "grocery", "groceries", "inc", "llc", "co", "corp", "company", "the", "no", "number",
}  # fmt: skip


# Numbers that are part of a store's name ("Food 4 Less") rather than a store number.
_NAME_NUMBERS = {"4"}


def _ends_name(token: str, after_first: bool) -> bool:
    """A store number ("#552", "0123") ends the name; what follows is usually the address."""
    plain = re.sub(r"[^\w]", "", token)
    return after_first and any(c.isdigit() for c in plain) and plain not in _NAME_NUMBERS


def _normalize(name: str) -> list[str]:
    decomposed = unicodedata.normalize("NFKD", name.casefold().replace("&", " and "))
    plain = "".join(c for c in decomposed if not unicodedata.combining(c))
    plain = re.sub(r"['’`]", "", plain)  # "joe's" -> "joes"
    tokens = re.findall(r"[^\W_]+", plain)
    out: list[str] = []
    for token in tokens:
        if _ends_name(token, bool(out)):
            break
        out.append(token)
    return out


def _chain(tokens: list[str]) -> tuple[str, str] | None:
    joined = " ".join(tokens)
    squashed = joined.replace(" ", "")
    for display, key, aliases in COMMON_CHAINS:
        for form in (key, *aliases):
            if joined == form or joined.startswith(form + " ") or squashed == form.replace(" ", ""):
                return display, key
    return None


def store_key(name: str | None) -> str:
    """How store names are matched: the chain's key, or the name without numbers and filler."""
    tokens = _normalize(name or "")
    chain = _chain(tokens)
    if chain is not None:
        return chain[1]
    kept = [t for t in tokens if t not in _FILLER] or tokens
    return " ".join(kept[:4])[:100]


def store_label(name: str) -> str:
    """A store name to suggest: the chain's own spelling, or the name without its store number."""
    tokens = _normalize(name)
    chain = _chain(tokens)
    if chain is not None:
        return chain[0]
    # The same tokens and rule as store_key, so a suggestion's key is the key of what it came
    # from: "Fresh 4-You #12" keeps "4-You", and "Fresh Corner-12" keeps "Corner".
    kept: list[str] = []
    seen = 0
    for word in name.split():
        end = None
        for token in re.finditer(r"[^\W_]+", word):
            if _ends_name(token.group(), seen > 0):
                end = token.start()
                break
            seen += 1
        if end is None:
            kept.append(word)
            continue
        if part := word[:end].rstrip("-#/.,_ "):
            kept.append(part)
        break
    label = " ".join(kept)[:100]
    # Receipts print in capitals; "JOE'S MARKET" reads better as "Joe's Market".
    return " ".join(w.capitalize() for w in label.split()) if label.isupper() else label


@dataclass(frozen=True)
class StoreSuggestion:
    name: str
    # True when plans there can use the user's receipt prices from the last 60 days.
    has_receipt_prices: bool


async def store_suggestions(session: AsyncSession, user_id: uuid.UUID) -> list[StoreSuggestion]:
    """A3's store suggestions: stores from the user's receipts first, then common chains."""
    since = datetime.now(UTC) - RECEIPT_MEMORY
    priced = await ReceiptPriceRepository(session).store_keys_since(user_id, since)
    names = await InventoryScanRepository(session).recent_store_names(user_id)
    suggestions: list[StoreSuggestion] = []
    seen: set[str] = set()
    for name in names:
        key = store_key(name)
        if key and key not in seen:
            seen.add(key)
            suggestions.append(StoreSuggestion(store_label(name), key in priced))
    for display, key, _ in COMMON_CHAINS:
        if key not in seen:
            seen.add(key)
            suggestions.append(StoreSuggestion(display, key in priced))
    return suggestions
