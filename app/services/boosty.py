from dataclasses import dataclass
from datetime import UTC, datetime
from typing import Annotated
from uuid import UUID

from pydantic import BaseModel, Field, StrictBool

from app.extensions.parsers.exceptions import FeedUnavailable
from app.services.http import HttpRequestError, HttpService

BOOSTY_AUTHOR_PATTERN = r"[A-Za-z0-9_-][A-Za-z0-9_.-]*"


@dataclass(frozen=True)
class BoostyVideoPost:
    id: str
    author: str
    title: str
    published_at: datetime


class _ContentBlock(BaseModel):
    type: str
    title: str | None = None
    complete: StrictBool | None = None
    status: str | None = None

    @property
    def is_video(self) -> bool:
        return self.type == "video" or (
            self.type == "ok_video" and self.complete is True and self.status == "ok"
        )


class _Author(BaseModel):
    slug: str = Field(alias="blogUrl", pattern=f"^{BOOSTY_AUTHOR_PATTERN}$")


class _Post(BaseModel):
    id: UUID
    user: _Author
    title: str | None
    publish_time: Annotated[int, Field(alias="publishTime", strict=True, gt=0)]
    has_access: StrictBool = Field(alias="hasAccess")
    is_published: StrictBool = Field(alias="isPublished")
    is_blocked: StrictBool = Field(alias="isBlocked")
    is_deleted: StrictBool = Field(alias="isDeleted")
    data: list[_ContentBlock]

    def as_public_video(self) -> BoostyVideoPost | None:
        if (
            not self.has_access
            or not self.is_published
            or self.is_blocked
            or self.is_deleted
        ):
            return None

        video = next((block for block in self.data if block.is_video), None)
        if video is None:
            return None

        title = (
            (self.title or "").strip() or (video.title or "").strip() or "Boosty video"
        )
        return BoostyVideoPost(
            id=str(self.id),
            author=self.user.slug,
            title=title,
            published_at=datetime.fromtimestamp(self.publish_time, UTC),
        )


class _PostList(BaseModel):
    data: list[_Post]


class BoostyClient:
    _base_url = "https://api.boosty.to/v1/blog"
    _post_limit = 50

    @classmethod
    async def get_video_posts(cls, author: str) -> list[BoostyVideoPost]:
        url = f"{cls._base_url}/{author}/post/?limit={cls._post_limit}"
        try:
            payload = await HttpService.get_json(url, expected_status=200)
            page = _PostList.model_validate(payload)
            return [
                video
                for post in page.data
                if (video := post.as_public_video()) is not None
            ]
        except HttpRequestError as exc:
            reason = (
                f"boosty_http_{exc.status}"
                if exc.status is not None
                else "boosty_request_failed"
            )
            raise FeedUnavailable(url, reason) from exc
        except (ValueError, OverflowError, OSError) as exc:
            raise FeedUnavailable(url, "boosty_invalid_response") from exc
