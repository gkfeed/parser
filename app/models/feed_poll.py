from datetime import datetime

from sqlalchemy import DateTime, ForeignKey, Identity
from sqlalchemy.orm import Mapped, mapped_column

from ._base import Base


class FeedPollState(Base):
    __tablename__ = "feed_poll_state"

    feed_id: Mapped[int] = mapped_column(
        ForeignKey("feed.id", ondelete="CASCADE"), primary_key=True
    )
    consecutive_failures: Mapped[int] = mapped_column()
    last_polled_at: Mapped[datetime] = mapped_column(DateTime(timezone=True))
    last_success_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))


class FeedPollEvent(Base):
    __tablename__ = "feed_poll_event"

    id: Mapped[int] = mapped_column(Identity(), primary_key=True)
    feed_id: Mapped[int] = mapped_column(
        ForeignKey("feed.id", ondelete="CASCADE"), index=True
    )
    kind: Mapped[str] = mapped_column()
    feed_title: Mapped[str] = mapped_column()
    occurred_at: Mapped[datetime] = mapped_column(DateTime(timezone=True))
    reason: Mapped[str | None] = mapped_column()
    last_success_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
