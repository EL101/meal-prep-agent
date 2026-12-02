from functools import lru_cache
from typing import Annotated

from fastapi import Depends, HTTPException, status
from fastapi.security import HTTPAuthorizationCredentials, HTTPBearer
from sqlalchemy.ext.asyncio import AsyncSession

from app.config import Settings, get_settings
from app.db import get_session
from app.models.user import User
from app.services.auth import InvalidTokenError, SupabaseTokenVerifier
from app.services.kroger import KrogerClient, kroger_client
from app.services.photo_storage import PhotoStorage, StorageError, SupabasePhotoStorage
from app.services.plan_generation import PlanGenerator
from app.services.plan_jobs import PlanJobQueue, build_pricer, plan_job_queue
from app.services.user import get_or_create_user

# Use in routes as `session: SessionDep`, then pass it to a service.
SessionDep = Annotated[AsyncSession, Depends(get_session)]
SettingsDep = Annotated[Settings, Depends(get_settings)]


@lru_cache
def get_token_verifier() -> SupabaseTokenVerifier:
    return SupabaseTokenVerifier(get_settings())


_bearer = HTTPBearer(auto_error=False)


async def get_current_user(
    session: SessionDep,
    verifier: Annotated[SupabaseTokenVerifier, Depends(get_token_verifier)],
    credentials: Annotated[HTTPAuthorizationCredentials | None, Depends(_bearer)],
) -> User:
    if credentials is None:
        raise HTTPException(
            status.HTTP_401_UNAUTHORIZED,
            "Not authenticated",
            headers={"WWW-Authenticate": "Bearer"},
        )
    try:
        claims = await verifier.verify(credentials.credentials)
    except InvalidTokenError:
        raise HTTPException(
            status.HTTP_401_UNAUTHORIZED,
            "Invalid or expired token",
            headers={"WWW-Authenticate": "Bearer"},
        ) from None
    return await get_or_create_user(session, claims)


# Use in any route that needs a signed-in user: `user: CurrentUserDep`.
CurrentUserDep = Annotated[User, Depends(get_current_user)]


@lru_cache
def get_plan_queue() -> PlanJobQueue:
    return plan_job_queue(get_settings())


PlanQueueDep = Annotated[PlanJobQueue, Depends(get_plan_queue)]


def get_plan_pricer() -> PlanGenerator:
    return build_pricer(get_settings())


# Re-prices a plan after a swap; never calls Claude.
PlanPricerDep = Annotated[PlanGenerator, Depends(get_plan_pricer)]


def get_photo_storage() -> PhotoStorage:
    try:
        return SupabasePhotoStorage(get_settings())
    except StorageError:
        raise HTTPException(
            status.HTTP_503_SERVICE_UNAVAILABLE, "Photo scanning isn't set up on this server."
        ) from None


PhotoStorageDep = Annotated[PhotoStorage, Depends(get_photo_storage)]


def get_kroger() -> KrogerClient | None:
    return kroger_client(get_settings())


KrogerDep = Annotated[KrogerClient | None, Depends(get_kroger)]
