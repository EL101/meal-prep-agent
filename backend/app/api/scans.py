import uuid
from typing import Annotated

from fastapi import APIRouter, File, Form, HTTPException, UploadFile, status

from app.api.deps import CurrentUserDep, PhotoStorageDep, PlanQueueDep, SessionDep
from app.models.inventory_scan import PhotoKind
from app.schemas.scan import ScanRead
from app.services import scan as scan_service
from app.services.photo_storage import MAX_PHOTO_BYTES

router = APIRouter(prefix="/scans", tags=["scans"])


@router.post("", response_model=ScanRead, status_code=status.HTTP_202_ACCEPTED)
async def create_scan(
    user: CurrentUserDep,
    session: SessionDep,
    storage: PhotoStorageDep,
    queue: PlanQueueDep,
    photos: Annotated[list[UploadFile], File(description="1 to 5 receipt or fridge photos")],
    kinds: Annotated[list[PhotoKind], Form(description="Each photo's kind, in the same order")],
) -> ScanRead:
    """Upload A1's photos. The scan comes back pending; poll `GET /scans/{id}` until it's ready."""
    if len(kinds) != len(photos):
        raise HTTPException(status.HTTP_422_UNPROCESSABLE_CONTENT, "Give one kind per photo.")
    uploaded = []
    for photo, kind in zip(photos, kinds, strict=True):
        # One byte over the limit is enough to say it's too big, without reading it all.
        uploaded.append(scan_service.UploadedPhoto(kind, await photo.read(MAX_PHOTO_BYTES + 1)))
    try:
        scan = await scan_service.create_scan(session, user, storage, queue, uploaded)
    except scan_service.ScanPhotoError as e:
        raise HTTPException(status.HTTP_422_UNPROCESSABLE_CONTENT, str(e)) from None
    except scan_service.ScanUploadError as e:
        raise HTTPException(status.HTTP_502_BAD_GATEWAY, str(e)) from None
    return ScanRead.model_validate(scan)


@router.get("/{scan_id}", response_model=ScanRead)
async def read_scan(scan_id: uuid.UUID, user: CurrentUserDep, session: SessionDep) -> ScanRead:
    try:
        return ScanRead.model_validate(await scan_service.get_scan(session, user, scan_id))
    except scan_service.ScanNotFoundError:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "Scan not found") from None
