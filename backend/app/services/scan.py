"""Kitchen scans: store the A1 photos, have Claude read them in a job, and read scans back.

POST /scans saves the photos and a pending scan, then queues the job, like POST /plans. The
job downloads the photos, asks Claude what's in them, and saves the items for A2. Items only
reach a plan once the user confirms them there.
"""

import asyncio
import logging
import math
import re
import uuid
from collections.abc import Callable, Sequence
from dataclasses import dataclass
from datetime import UTC, datetime, timedelta
from typing import Protocol

from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker

from app.config import Settings
from app.models.inventory_scan import Doubt, InventoryScan, PhotoKind, ScanStatus
from app.models.user import User
from app.repositories.inventory_scan import InventoryScanRepository
from app.services.kitchen_ai import KitchenReader, KitchenScanResult, ScanError, ScanPhoto
from app.services.package_sizes import NoPackageSizes, PackageSizeSource, apply_package_sizes
from app.services.photo_storage import (
    MAX_PHOTO_BYTES,
    PhotoStorage,
    StorageError,
    sniff_image_type,
)
from app.services.pricing import bls_items
from app.services.receipt_memory import save_scan_prices

logger = logging.getLogger(__name__)

MAX_PHOTOS = 5
MAX_ITEMS = 200

_EXTENSIONS = {"image/jpeg": "jpg", "image/png": "png", "image/webp": "webp", "image/gif": "gif"}


class ScanNotFoundError(Exception):
    pass


class ScanPhotoError(Exception):
    """A photo can't be used. The message is shown to the user on A1."""


class ScanUploadError(Exception):
    """The photos couldn't be stored. Safe to retry."""


@dataclass(frozen=True)
class UploadedPhoto:
    kind: PhotoKind
    data: bytes


class ScanJobQueue(Protocol):
    async def enqueue_scan(self, scan_id: uuid.UUID) -> None: ...


async def create_scan(
    session: AsyncSession,
    user: User,
    storage: PhotoStorage,
    queue: ScanJobQueue,
    photos: Sequence[UploadedPhoto],
) -> InventoryScan:
    if not 1 <= len(photos) <= MAX_PHOTOS:
        raise ScanPhotoError(f"Add 1 to {MAX_PHOTOS} photos.")
    typed: list[tuple[UploadedPhoto, str]] = []
    for n, photo in enumerate(photos, start=1):
        if len(photo.data) > MAX_PHOTO_BYTES:
            raise ScanPhotoError(f"Photo {n} is too large. Use photos under 5 MB.")
        content_type = sniff_image_type(photo.data)
        if content_type is None:
            raise ScanPhotoError(f"Photo {n} isn't a JPEG, PNG, WebP or GIF image.")
        typed.append((photo, content_type))

    scan = InventoryScan(id=uuid.uuid4(), user_id=user.id, status=ScanStatus.PENDING, items=[])
    stored = []
    try:
        for n, (photo, content_type) in enumerate(typed, start=1):
            path = f"{user.id}/{scan.id}/{n}.{_EXTENSIONS[content_type]}"
            await storage.upload(path, photo.data, content_type)
            stored.append({"path": path, "kind": photo.kind.value, "content_type": content_type})
    except StorageError as e:
        logger.error("scan %s: photo upload failed: %s", scan.id, e)
        raise ScanUploadError("Couldn't upload your photos. Try again.") from e
    scan.photos = stored

    repo = InventoryScanRepository(session)
    await repo.add(scan)
    await session.commit()
    try:
        await queue.enqueue_scan(scan.id)
    except Exception:
        logger.exception("couldn't queue scan %s", scan.id)
        scan.status = ScanStatus.FAILED
        scan.error = "Couldn't start reading your photos. Try again."
        await session.commit()
    return scan


async def get_scan(session: AsyncSession, user: User, scan_id: uuid.UUID) -> InventoryScan:
    scan = await InventoryScanRepository(session).get_for_user(scan_id, user.id)
    if scan is None:
        raise ScanNotFoundError
    return scan


MAX_ALTERNATIVES = 3
# A name Claude wrote as a choice: "salsa or marinara", or, on an unsure item, single words
# joined by slashes, "salsa/marinara". "tomato/basil sauce", "1/2 gallon milk" and "w/" are
# names, not choices.
_OR = re.compile(r"\s+or\s+", re.IGNORECASE)
_SLASHED = re.compile(r"[^\W\d]{3,}(?:\s*/\s*[^\W\d]{3,})+")


def _plain(name: str) -> str:
    return " ".join(name.split()).strip(" ?.,()[]")[:100]


def _choice(name: str, sure: bool) -> list[str] | None:
    """A name Claude wrote as a choice, as its options. None when it isn't a choice, and []
    when it is one that can't be split safely.

    "salsa, pesto, or marinara" is a list. One comma without the Oxford comma could be a list
    ("salsa, pesto or marinara") or one food's qualifier ("milk, 2% or whole"), so that one
    isn't split.
    """
    text = " ".join(name.replace("(", " ").replace(")", " ").replace("?", " ").split())
    # "salsa/marinara" from an unsure item is a choice; from a sure one, like "tomato/basil",
    # it's one food's name.
    if not sure and _SLASHED.fullmatch(text):
        parts = text.split("/")
    else:
        parts = _OR.split(text)
        if len(parts) < 2:
            return None
        first = parts[0]
        if first.endswith(",") or first.count(",") >= 2:
            parts = [*first.split(","), *parts[1:]]
        elif "," in first:
            return []
    options = list(dict.fromkeys(p for p in map(_plain, parts) if p))
    return options if len(options) >= 2 else []


def _question(item, name: str) -> tuple[str, Doubt | None, list[str] | None]:
    """The item's name, and for an unsure one what A2 asks: (name, doubt, alternatives).

    Claude can still write a choice into the name or leave doubt out; this turns whatever it
    returns into one of the three questions A2 knows how to ask.
    """
    options = _choice(name, item.sure)
    if options:
        return options[0], Doubt.IDENTITY, options[:MAX_ALTERNATIVES]
    name = _plain(name)
    if options is not None:
        # A choice that can't be split safely: ask about it as written.
        return name, Doubt.PRESENCE, None
    if item.sure:
        return name, None, None
    if item.doubt in (Doubt.AMOUNT, Doubt.SIZE):
        return name, Doubt.AMOUNT, None
    if item.doubt == Doubt.PRESENCE:
        return name, item.doubt, None
    options = [_plain(a) for a in item.alternatives or [] if isinstance(a, str)]
    options = list(dict.fromkeys(o for o in [name, *options] if o))
    options = list({o.casefold(): o for o in reversed(options)}.values())[::-1]
    if len(options) >= 2:
        return name, Doubt.IDENTITY, options[:MAX_ALTERNATIVES]
    return name, Doubt.PRESENCE, None


def clean_items(result: KitchenScanResult, photos: list[dict]) -> list[dict]:
    """Claude's items as stored on the scan: tidied, with prices only from receipt photos."""
    items: list[dict] = []
    seen: set[str] = set()
    for item in result.items:
        name, doubt, alternatives = _question(item, item.name)
        if not name or name.casefold() in seen:
            continue
        seen.add(name.casefold())
        index = item.photo - 1 if 1 <= item.photo <= len(photos) else 0
        source = photos[index]["kind"] if photos else PhotoKind.FRIDGE.value
        quantity = item.quantity if item.quantity and math.isfinite(item.quantity) else None
        if quantity is not None and quantity <= 0:
            quantity = None
        unit = " ".join((item.unit or "").split())[:32] or None
        entry = {
            "name": name,
            "quantity": round(quantity, 2) if quantity is not None else None,
            "unit": unit,
            "sure": doubt is None,
            "doubt": doubt,
            "alternatives": alternatives,
            "note": " ".join(item.note.split())[:120],
            "source": source,
            "price_cents": None,
            "package_count": None,
            "package_grams": None,
            "price_key": None,
            "upc": None,
            # Where the package size came from; see package_sizes.SizeSource.
            "size_source": None,
        }
        if source == PhotoKind.RECEIPT and item.price_cents and 0 < item.price_cents < 100_000:
            entry["price_cents"] = int(item.price_cents)
            count = item.package_count or 1
            entry["package_count"] = count if 0 < count <= 100 else 1
            grams = item.package_grams
            entry["package_grams"] = grams if grams and 0 < grams <= 50_000 else None
            entry["price_key"] = item.price_key if item.price_key in bls_items() else None
            upc = "".join(c for c in item.upc or "" if c.isdigit())
            entry["upc"] = upc if 8 <= len(upc) <= 14 else None
        items.append(entry)
        if len(items) >= MAX_ITEMS:
            break
    return items


async def read_scan(
    session: AsyncSession,
    scan_id: uuid.UUID,
    reader: KitchenReader,
    storage: PhotoStorage,
    settings: Settings,
    sizes: PackageSizeSource | None = None,
) -> None:
    """Fill in a pending scan's items, or mark it failed with a message for the user."""
    repo = InventoryScanRepository(session)
    scan = await repo.get(scan_id)
    if scan is None or scan.status != ScanStatus.PENDING:
        logger.info("scan %s is not pending; skipping", scan_id)
        return
    photos = list(scan.photos)
    await session.rollback()  # Don't hold a transaction open through Claude.

    items: list[dict] | None = None
    store_name: str | None = None
    error: str | None = None
    try:
        async with asyncio.timeout(settings.scan_deadline_seconds):
            images = [
                ScanPhoto(
                    kind=PhotoKind(p["kind"]),
                    content_type=p["content_type"],
                    data=await storage.download(p["path"]),
                )
                for p in photos
            ]
            result = await reader.read(images)
        items = clean_items(result, photos)
        store_name = " ".join((result.store_name or "").split())[:200] or None
    except ScanError as e:
        error = str(e)
    except StorageError:
        logger.exception("scan %s: couldn't download photos", scan_id)
        error = "Couldn't open your photos. Try again."
    except TimeoutError:
        logger.error("scan %s ran past its deadline", scan_id)
        error = "Reading your photos took too long. Try again with fewer photos."
    except Exception:
        logger.exception("scan %s failed", scan_id)
        error = "Something went wrong reading your photos. Try again."

    if items is not None:
        # Package sizes from the receipt's barcodes: best effort, with their own time limit.
        try:
            await apply_package_sizes(items, sizes or NoPackageSizes(), store_name, scan_id)
        except Exception:
            logger.exception("scan %s: package sizes failed; keeping Claude's guesses", scan_id)

    scan = await repo.get_pending_for_update(scan_id)
    if scan is None:
        # Gone, or another run of this job already finished it.
        logger.info("scan %s is no longer pending; not saving", scan_id)
        return
    scan.claude_input_tokens = reader.input_tokens
    scan.claude_output_tokens = reader.output_tokens
    if items is None:
        scan.status = ScanStatus.FAILED
        scan.error = error
    else:
        scan.items = items
        scan.store_name = store_name
        scan.status = ScanStatus.READY
        scan.error = None
        # Remembered for later plans at this store (see receipt_memory).
        await save_scan_prices(session, scan)
    await session.commit()
    # The items are saved, and the app re-uploads from the phone for any new scan, so nothing
    # reads these photos again. Paths stay on the row so deleting the account still covers
    # them if this fails.
    await _delete_photos(storage, photos, scan_id)
    logger.info(
        "scan %s %s: %d items; claude tokens in=%s out=%s",
        scan_id,
        scan.status,
        len(scan.items or []),
        scan.claude_input_tokens,
        scan.claude_output_tokens,
    )


async def _delete_photos(storage: PhotoStorage, photos: list[dict], scan_id: uuid.UUID) -> None:
    try:
        await storage.delete([p["path"] for p in photos if p.get("path")])
    except StorageError:
        logger.warning("scan %s: couldn't delete its photos", scan_id, exc_info=True)


# A scan pending this long lost its job (a restart, say): reads end within minutes.
STALE_SCAN = timedelta(hours=1)


async def expire_stale_scans(
    session: AsyncSession, storage: PhotoStorage, now: datetime | None = None
) -> int:
    """Fail scans whose job never finished and delete their photos. Returns how many."""
    now = now or datetime.now(UTC)
    scans = await InventoryScanRepository(session).pending_created_before(now - STALE_SCAN)
    for scan in scans:
        scan.status = ScanStatus.FAILED
        scan.error = "Reading your photos took too long. Try again."
    await session.commit()
    for scan in scans:
        await _delete_photos(storage, list(scan.photos or []), scan.id)
    if scans:
        logger.info("expired %d stale scans", len(scans))
    return len(scans)


async def run_scan_job(
    sessionmaker: async_sessionmaker[AsyncSession],
    scan_id: uuid.UUID,
    make_reader: Callable[[], KitchenReader],
    make_storage: Callable[[], PhotoStorage],
    settings: Settings,
    sizes: PackageSizeSource | None = None,
) -> None:
    async with sessionmaker() as session:
        try:
            reader = make_reader()
            storage = make_storage()
        except (ScanError, StorageError) as e:
            scan = await InventoryScanRepository(session).get(scan_id)
            if scan is not None and scan.status == ScanStatus.PENDING:
                scan.status = ScanStatus.FAILED
                scan.error = str(e) if isinstance(e, ScanError) else "Photo storage isn't set up."
                await session.commit()
            return
        await read_scan(session, scan_id, reader, storage, settings, sizes)
