from typing import Annotated

from fastapi import APIRouter, HTTPException, Query, status

from app.api.deps import CurrentUserDep, KrogerDep, SessionDep
from app.schemas.scan import (
    KrogerStoreRead,
    KrogerStoresRead,
    StoreSuggestionRead,
    StoreSuggestionsRead,
)
from app.services.kroger import KrogerError
from app.services.stores import store_suggestions

router = APIRouter(prefix="/stores", tags=["stores"])


@router.get("/suggestions", response_model=StoreSuggestionsRead)
async def suggestions(user: CurrentUserDep, session: SessionDep) -> StoreSuggestionsRead:
    """A3's store suggestions: stores from the user's receipts, then common chains."""
    found = await store_suggestions(session, user.id)
    return StoreSuggestionsRead(
        stores=[
            StoreSuggestionRead(name=s.name, has_receipt_prices=s.has_receipt_prices) for s in found
        ]
    )


@router.get("/kroger", response_model=KrogerStoresRead)
async def kroger_stores(
    user: CurrentUserDep,
    kroger: KrogerDep,
    zip: Annotated[str, Query(pattern=r"^\d{5}$", description="A 5-digit US ZIP code")],
) -> KrogerStoresRead:
    """Kroger-family stores near a ZIP code, for A3's store picker. Plans at one get its prices."""
    if kroger is None:
        raise HTTPException(
            status.HTTP_503_SERVICE_UNAVAILABLE, "Kroger prices aren't set up on this server."
        )
    try:
        stores = await kroger.stores_near(zip)
    except KrogerError:
        raise HTTPException(
            status.HTTP_502_BAD_GATEWAY, "Couldn't reach Kroger right now. Try again."
        ) from None
    return KrogerStoresRead(
        stores=[
            KrogerStoreRead(
                location_id=s.location_id, name=s.name, chain=s.chain, address=s.address
            )
            for s in stores
        ]
    )
