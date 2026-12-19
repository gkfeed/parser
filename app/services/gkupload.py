import hashlib
import time
from pathlib import PurePosixPath
from tempfile import TemporaryFile
from typing import BinaryIO
from uuid import uuid4

import aiohttp
import jwt

from app.configs.env import GKUPLOAD_URL, UPLOADS_JWT_SECRET
from app.services.http import HttpService


class GkUploadError(Exception):
    """GkUpload could not store the story video."""


class GkUploadUploader:
    max_file_size = 20_000_000
    ttl_seconds = 48 * 60 * 60

    @classmethod
    async def upload_with_url(cls, url: str) -> str:
        timeout = aiohttp.ClientTimeout(total=120)
        async with aiohttp.ClientSession(timeout=timeout) as session:
            with TemporaryFile() as video:
                async with session.get(url, headers=HttpService.headers) as source:
                    size, digest = await cls._download_mp4(source, video)
                video.seek(0)
                uploaded_url = f"{GKUPLOAD_URL.rstrip('/')}/files/{uuid4()}"
                headers = {
                    "Authorization": f"Bearer {cls._writer_token()}",
                    "Content-Length": str(size),
                    "Content-Type": "video/mp4",
                    "X-Content-SHA256": digest,
                    "X-Upload-TTL-Seconds": str(cls.ttl_seconds),
                }
                async with session.put(
                    uploaded_url, data=video, headers=headers, allow_redirects=False
                ) as response:
                    if response.status not in (200, 201):
                        raise GkUploadError(f"GkUpload returned HTTP {response.status}")
        return uploaded_url

    @classmethod
    async def _download_mp4(
        cls, response: aiohttp.ClientResponse, video: BinaryIO
    ) -> tuple[int, str]:
        response.raise_for_status()
        if not cls._is_mp4(response):
            raise GkUploadError("Source file is not an MP4 video")
        if (response.content_length or 0) > cls.max_file_size:
            raise GkUploadError("Source file exceeds GkUpload's size limit")

        digest = hashlib.sha256()
        size = 0
        async for chunk in response.content.iter_chunked(65536):
            size += len(chunk)
            if size > cls.max_file_size:
                raise GkUploadError("Source file exceeds GkUpload's size limit")
            digest.update(chunk)
            video.write(chunk)

        if size == 0:
            raise GkUploadError("Source file is empty")
        return size, digest.hexdigest()

    @staticmethod
    def _is_mp4(response: aiohttp.ClientResponse) -> bool:
        if response.content_type == "video/mp4":
            return True
        if response.content_type != "application/octet-stream":
            return False
        disposition = response.content_disposition
        filename = disposition.filename if disposition else None
        return PurePosixPath(filename or response.url.path).suffix.lower() == ".mp4"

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
