import hashlib
import time
from pathlib import PurePosixPath
from tempfile import TemporaryFile
from typing import BinaryIO, ClassVar
from uuid import uuid4

import aiohttp
import jwt

from app.configs.env import GKUPLOAD_URL, UPLOADS_JWT_SECRET
from app.services.http import HttpService


class GkUploadError(Exception):
    """GkUpload could not store the story media."""


class GkUploadUploader:
    # Media types accepted by the gkupload service.
    media_types: ClassVar[dict[str, str]] = {
        ".avif": "image/avif",
        ".gif": "image/gif",
        ".jpeg": "image/jpeg",
        ".jpg": "image/jpeg",
        ".mp4": "video/mp4",
        ".png": "image/png",
        ".webp": "image/webp",
    }
    max_file_size = 20_000_000
    ttl_seconds = 48 * 60 * 60

    @classmethod
    async def upload_with_url(cls, url: str) -> str:
        timeout = aiohttp.ClientTimeout(total=120)
        async with aiohttp.ClientSession(timeout=timeout) as session:
            with TemporaryFile() as media:
                async with session.get(url, headers=HttpService.headers) as source:
                    source.raise_for_status()
                    media_type = cls._media_type(source)
                    size, digest = await cls._download(source, media)
                media.seek(0)
                uploaded_url = f"{GKUPLOAD_URL.rstrip('/')}/files/{uuid4()}"
                headers = {
                    "Authorization": f"Bearer {cls._writer_token()}",
                    "Content-Length": str(size),
                    "Content-Type": media_type,
                    "X-Content-SHA256": digest,
                    "X-Upload-TTL-Seconds": str(cls.ttl_seconds),
                }
                async with session.put(
                    uploaded_url, data=media, headers=headers, allow_redirects=False
                ) as response:
                    if response.status not in (200, 201):
                        raise GkUploadError(f"GkUpload returned HTTP {response.status}")
        return uploaded_url

    @classmethod
    async def _download(
        cls, response: aiohttp.ClientResponse, media: BinaryIO
    ) -> tuple[int, str]:
        if (response.content_length or 0) > cls.max_file_size:
            raise GkUploadError("Source file exceeds GkUpload's size limit")

        digest = hashlib.sha256()
        size = 0
        async for chunk in response.content.iter_chunked(65536):
            size += len(chunk)
            if size > cls.max_file_size:
                raise GkUploadError("Source file exceeds GkUpload's size limit")
            digest.update(chunk)
            media.write(chunk)

        if size == 0:
            raise GkUploadError("Source file is empty")
        return size, digest.hexdigest()

    @classmethod
    def _media_type(cls, response: aiohttp.ClientResponse) -> str:
        if response.content_type in cls.media_types.values():
            return response.content_type
        if response.content_type != "application/octet-stream":
            raise GkUploadError(f"Unsupported media type: {response.content_type}")

        disposition = response.content_disposition
        filename = disposition.filename if disposition else None
        suffix = PurePosixPath(filename or response.url.path).suffix.lower()
        if suffix not in cls.media_types:
            raise GkUploadError("Cannot determine source media type")
        return cls.media_types[suffix]

    @staticmethod
    def _writer_token() -> str:
        return jwt.encode(
            {
                "iss": "gkfeed",
                "aud": "uploads",
                "exp": int(time.time()) + 300,
                "scope": "files:write",
            },
            UPLOADS_JWT_SECRET,
            algorithm="HS256",
        )
