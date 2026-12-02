"""Kitchen photos in a private Supabase Storage bucket.

Only the backend touches the bucket, with the Supabase secret key, so it needs no storage
policies. The bucket is created on the first upload if it doesn't exist yet.
"""

import logging
from collections.abc import Sequence
from typing import Protocol

import httpx

from app.config import Settings

logger = logging.getLogger(__name__)

MAX_PHOTO_BYTES = 5 * 1024 * 1024  # Claude's limit for one image


class StorageError(Exception):
    pass


class PhotoStorage(Protocol):
    async def upload(self, path: str, data: bytes, content_type: str) -> None: ...

    async def download(self, path: str) -> bytes: ...

    async def delete(self, paths: Sequence[str]) -> None: ...


class SupabasePhotoStorage:
    def __init__(self, settings: Settings, transport: httpx.AsyncBaseTransport | None = None):
        if not settings.supabase_url or not settings.supabase_secret_key:
            raise StorageError("SUPABASE_URL and SUPABASE_SECRET_KEY must be set to store photos")
        self._base = f"{settings.supabase_url.rstrip('/')}/storage/v1"
        self._bucket = settings.kitchen_photos_bucket
        # Secret keys aren't JWTs: Supabase wants them on `apikey` only, not as a Bearer.
        self._headers = {"apikey": settings.supabase_secret_key}
        self._transport = transport

    def _client(self) -> httpx.AsyncClient:
        extra = {"transport": self._transport} if self._transport else {}
        return httpx.AsyncClient(timeout=30, headers=self._headers, **extra)

    async def upload(self, path: str, data: bytes, content_type: str) -> None:
        async with self._client() as client:
            resp = await self._put(client, path, data, content_type)
            if resp.status_code in (400, 404) and "bucket" in resp.text.lower():
                await self._create_bucket(client)
                resp = await self._put(client, path, data, content_type)
            if resp.is_error:
                logger.error("photo upload failed: %s %s", resp.status_code, resp.text[:300])
                raise StorageError(f"upload failed with {resp.status_code}")

    async def _put(
        self, client: httpx.AsyncClient, path: str, data: bytes, content_type: str
    ) -> httpx.Response:
        try:
            return await client.post(
                f"{self._base}/object/{self._bucket}/{path}",
                content=data,
                headers={"Content-Type": content_type, "x-upsert": "true"},
            )
        except httpx.HTTPError as e:
            raise StorageError(str(e)) from e

    async def _create_bucket(self, client: httpx.AsyncClient) -> None:
        try:
            resp = await client.post(
                f"{self._base}/bucket",
                json={
                    "id": self._bucket,
                    "name": self._bucket,
                    "public": False,
                    "file_size_limit": MAX_PHOTO_BYTES,
                    "allowed_mime_types": ["image/jpeg", "image/png", "image/webp", "image/gif"],
                },
            )
        except httpx.HTTPError as e:
            raise StorageError(str(e)) from e
        # 409 (or 400 "already exists") means another request made it first.
        if resp.is_error and resp.status_code != 409 and "exist" not in resp.text.lower():
            logger.error("bucket create failed: %s %s", resp.status_code, resp.text[:300])
            raise StorageError(f"couldn't create the {self._bucket} bucket")
        logger.info("created storage bucket %s", self._bucket)

    async def download(self, path: str) -> bytes:
        try:
            async with self._client() as client:
                resp = await client.get(f"{self._base}/object/{self._bucket}/{path}")
        except httpx.HTTPError as e:
            raise StorageError(str(e)) from e
        if resp.is_error:
            raise StorageError(f"download failed with {resp.status_code}")
        return resp.content

    async def delete(self, paths: Sequence[str]) -> None:
        if not paths:
            return
        try:
            async with self._client() as client:
                resp = await client.request(
                    "DELETE", f"{self._base}/object/{self._bucket}", json={"prefixes": list(paths)}
                )
        except httpx.HTTPError as e:
            raise StorageError(str(e)) from e
        if resp.is_error:
            raise StorageError(f"delete failed with {resp.status_code}")


def sniff_image_type(data: bytes) -> str | None:
    """The image's media type from its first bytes, for the types Claude reads, else None."""
    if data.startswith(b"\xff\xd8\xff"):
        return "image/jpeg"
    if data.startswith(b"\x89PNG\r\n\x1a\n"):
        return "image/png"
    if data[:4] == b"RIFF" and data[8:12] == b"WEBP":
        return "image/webp"
    if data[:6] in (b"GIF87a", b"GIF89a"):
        return "image/gif"
    return None
