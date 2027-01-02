from datetime import UTC, datetime
from itertools import batched

import structlog
from sqlalchemy import column, func, select, tuple_, values
from sqlalchemy.ext.asyncio import AsyncSession

from app.models.item import Item as _Item
from app.models.item_hash import ItemHash
from app.serializers.feed import Feed, Item

from ._base import BaseRepository

logger = structlog.get_logger(__name__)
_BASELINE_PREFIX = "baseline:"
_BASELINE_LOCK_NAMESPACE = 0x595453
_MARKER_PREFIX = "marker:"
_MARKERS_LIMIT = 12


class ItemsRepository(BaseRepository):
    # Three parameters per fallback identity, below SQLite's 999-variable limit.
    _lookup_batch_size = 250

    async def get_all(self, feed: Feed) -> list[Item]:
        async with self._session_factory() as session:
            result = await session.execute(
                select(_Item).where(_Item.feed_id == feed.id)
            )
            return [self._serialize_item(i) for i in result.scalars().all()]

    async def add_items_to_feed(
        self,
        feed: Feed,
        items: list[Item],
        *,
        seed_at: datetime | None = None,
    ) -> list[Item]:
        async with self._session_factory() as session, session.begin():
            baseline = None
            if seed_at is not None and any(not item.hash for item in items):
                raise ValueError("Seeding requires item hashes")
            if seed_at is not None:
                baseline = await self._get_or_create_baseline(session, feed.id, seed_at)
            if baseline is not None:
                items = [item for item in items if item.date > baseline]

            unseen_items = await self._skip_known_hashes(session, feed.id, items)
            session.add_all(
                ItemHash(hash=item.hash, feed_id=feed.id)
                for item in unseen_items
                if item.hash
            )

            if seed_at is not None and baseline is None:
                return []

            new_rows = await self._new_item_rows(session, feed.id, unseen_items)
            session.add_all(new_rows)

        logger.info(
            "items_persisted",
            received=len(items),
            inserted=len(new_rows),
            known_hash_skipped=len(items) - len(unseen_items),
            existing_item_skipped=len(unseen_items) - len(new_rows),
            returned=len(unseen_items),
        )
        # Return items that passed the hash check, even if their row already exists.
        return unseen_items

    async def get_markers(self, feed: Feed) -> list[str]:
        async with self._session_factory() as session:
            result = await session.scalars(
                select(ItemHash.hash)
                .where(
                    ItemHash.feed_id == feed.id,
                    ItemHash.hash.startswith(_MARKER_PREFIX),
                )
                .order_by(ItemHash.id.desc())
                .limit(_MARKERS_LIMIT)
            )
            return [marker.removeprefix(_MARKER_PREFIX) for marker in result]

    async def add_markers(self, feed: Feed, markers: list[str]) -> None:
        # Row IDs keep the order, so the newest marker goes in last.
        new_markers = dict.fromkeys(_MARKER_PREFIX + m for m in reversed(markers))
        async with self._session_factory() as session, session.begin():
            result = await session.scalars(
                select(ItemHash.hash).where(
                    ItemHash.feed_id == feed.id, ItemHash.hash.in_(list(new_markers))
                )
            )
            for known in result:
                new_markers.pop(known, None)
            for marker in new_markers:
                session.add(ItemHash(hash=marker, feed_id=feed.id))
                await session.flush()

    @staticmethod
    async def _get_or_create_baseline(
        session: AsyncSession, feed_id: int, started_at: datetime
    ) -> datetime | None:
        # Serialize first-poll initialization and later hash claims through commit.
        await session.execute(
            select(func.pg_advisory_xact_lock(_BASELINE_LOCK_NAMESPACE, feed_id))
        )
        marker = await session.scalar(
            select(ItemHash.hash).where(
                ItemHash.feed_id == feed_id,
                ItemHash.hash.startswith(_BASELINE_PREFIX),
            )
        )
        if marker is not None:
            return datetime.fromisoformat(marker.removeprefix(_BASELINE_PREFIX))

        session.add(
            ItemHash(
                hash=_BASELINE_PREFIX + started_at.astimezone(UTC).isoformat(),
                feed_id=feed_id,
            )
        )
        return None

    async def _skip_known_hashes(
        self, session: AsyncSession, feed_id: int, items: list[Item]
    ) -> list[Item]:
        hashes = dict.fromkeys(item.hash for item in items if item.hash)
        known_hashes: set[str] = set()
        for batch in batched(hashes, self._lookup_batch_size):
            result = await session.scalars(
                select(ItemHash.hash).where(
                    ItemHash.feed_id == feed_id, ItemHash.hash.in_(batch)
                )
            )
            known_hashes.update(result)

        unseen_items = []
        for item in items:
            if item.hash and item.hash in known_hashes:
                logger.debug("item_skipped", reason="known_hash")
                continue
            if item.hash:
                known_hashes.add(item.hash)
            unseen_items.append(item)
        return unseen_items

    async def _new_item_rows(
        self, session: AsyncSession, feed_id: int, items: list[Item]
    ) -> list[_Item]:
        # Omitting date from the fallback identity is intentional.
        identities = dict.fromkeys((item.title, item.link, item.text) for item in items)
        existing: set[tuple[str, str, str]] = set()
        for batch in batched(identities, self._lookup_batch_size):
            candidates = values(column("title"), column("link"), column("text")).data(
                list(batch)
            )
            result = await session.execute(
                select(_Item.title, _Item.link, _Item.text).where(
                    _Item.feed_id == feed_id,
                    tuple_(_Item.title, _Item.link, _Item.text).in_(candidates),
                )
            )
            existing.update((title, link, text) for title, link, text in result)

        new_rows = []
        for item in items:
            identity = (item.title, item.link, item.text)
            if identity in existing:
                logger.debug("item_skipped", reason="existing_item")
                continue
            existing.add(identity)
            new_rows.append(
                _Item(
                    feed_id=feed_id,
                    title=item.title,
                    text=item.text,
                    date=item.date,
                    link=item.link,
                )
            )
        return new_rows

    @staticmethod
    def _serialize_item(model_item: _Item) -> Item:
        return Item(
            title=model_item.title,
            text=model_item.text,
            date=model_item.date,
            link=model_item.link,
        )
