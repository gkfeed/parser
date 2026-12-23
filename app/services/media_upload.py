import re

import aiohttp
import structlog

from app.configs.env import GKUPLOAD_URL, UPLOADS_JWT_SECRET
from app.services.catbox import CatboxUploader, CatboxUploadError
from app.services.gkupload import GkUploadError, GkUploadUploader
from app.services.litterbox import LitterboxUploader, LitterboxUploadError
from app.utils.logging import url_log_fields

logger = structlog.get_logger(__name__)


def _failure_reason(exc: Exception) -> str:
    # HttpRequestError keeps the original aiohttp error as its cause.
    cause = exc.__cause__ or exc
    if isinstance(cause, aiohttp.ClientResponseError):
        return f"HTTP {cause.status} from {cause.request_info.real_url.host}"
    if isinstance(cause, (GkUploadError, LitterboxUploadError)):
        return str(cause)
    if not isinstance(cause, CatboxUploadError):
        return type(cause).__name__

    # Catbox can echo the signed source URL, so log only short plain words.
    words = str(cause).split()[:20]
    return " ".join(
        word if re.fullmatch(r"[\w.,:;!'()-]{1,30}", word) else "<redacted>"
        for word in words
    )


class FallbackUploader:
    uploaders = (
        (GkUploadUploader, CatboxUploader, LitterboxUploader)
        if GKUPLOAD_URL and UPLOADS_JWT_SECRET
        else (CatboxUploader, LitterboxUploader)
    )

    @classmethod
    async def upload_with_url(cls, url: str) -> str | None:
        for uploader in cls.uploaders:
            try:
                return await uploader.upload_with_url(url)
            except Exception as exc:  # noqa: BLE001 - try the next uploader
                logger.warning(
                    "media_upload_failed",
                    uploader=uploader.__name__,
                    error_type=type(exc).__name__,
                    reason=_failure_reason(exc),
                    **url_log_fields(url),
                )

        return None
