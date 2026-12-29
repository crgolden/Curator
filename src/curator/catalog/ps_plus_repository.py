from __future__ import annotations

import uuid
from collections.abc import AsyncIterator, Iterable, Sequence
from contextlib import asynccontextmanager
from dataclasses import dataclass
from datetime import datetime
from enum import StrEnum
from typing import Any, Final

from psycopg import AsyncCursor
from psycopg.types.json import Jsonb
from psycopg_pool import AsyncConnectionPool

from curator.catalog.stopped_reason import WalkStoppedReason
from curator.psn._media import cover_image_url
from curator.psn._product_node import MEDIA_KEY, NAME_KEY, PLATFORMS_KEY
from curator.psn.store_client import StoreProduct

PS_PLUS_WALK_ADVISORY_LOCK_CLASS: Final = 4

PS_PLUS_REWARD_MEMBERSHIP_TYPE: Final = "PS_PLUS"

WALK_LOCK_KEY_PREFIX: Final = "ps-plus-walk:"


class PsPlusTier(StrEnum):
    EXTRA = "extra"
    PREMIUM = "premium"


_MEMBERSHIP_COLUMNS: Final = """
       m.title_id, c.tier, m.store_product_id, m.raw, {since_column} AS since_at,
       COALESCE(cache.game_id, owned.game_id) AS game_id, g.canonical_title
"""

_MEMBERSHIP_FROM: Final = """
FROM ps_plus_catalog_memberships m
JOIN ps_plus_catalog_categories c ON c.category_id = m.category_id
LEFT JOIN LATERAL (
    SELECT pcc.game_id FROM psn_catalog_cache pcc
    WHERE pcc.title_id = m.title_id AND pcc.game_id IS NOT NULL
    ORDER BY pcc.fetched_at DESC LIMIT 1
) cache ON true
LEFT JOIN LATERAL (
    SELECT le.game_id FROM library_entries le
    WHERE le.title_id = m.title_id
    ORDER BY le.last_seen_at DESC LIMIT 1
) owned ON true
LEFT JOIN games g ON g.game_id = COALESCE(cache.game_id, owned.game_id)
"""

UNCLAIMED_SQL: Final = (
    "SELECT"
    + _MEMBERSHIP_COLUMNS.format(since_column="m.first_seen_at")
    + _MEMBERSHIP_FROM
    + """
WHERE m.left_at IS NULL
  AND NOT EXISTS (
      SELECT 1 FROM library_entries held
      WHERE held.identity_sub = %s AND held.title_id = m.title_id AND held.is_active
  )
ORDER BY m.first_seen_at DESC, m.title_id
"""
)

ADDED_SQL: Final = (
    "SELECT"
    + _MEMBERSHIP_COLUMNS.format(since_column="m.first_seen_at")
    + _MEMBERSHIP_FROM
    + """
WHERE m.left_at IS NULL AND m.first_seen_at > %s
ORDER BY m.first_seen_at DESC, m.title_id
"""
)

LEAVING_SQL: Final = (
    "SELECT"
    + _MEMBERSHIP_COLUMNS.format(since_column="m.left_at")
    + _MEMBERSHIP_FROM
    + """
WHERE m.left_at IS NOT NULL AND m.left_at > %s
  AND EXISTS (
      SELECT 1 FROM entitlement_snapshots es
      WHERE es.identity_sub = %s AND es.title_id = m.title_id AND es.reward_membership_type = %s
  )
ORDER BY m.left_at DESC, m.title_id
"""
)

LAPSED_SQL: Final = """
SELECT DISTINCT ON (es.title_id)
       es.title_id, c.tier, m.store_product_id, m.raw, es.last_seen_at AS since_at,
       le.game_id, g.canonical_title
FROM entitlement_snapshots es
LEFT JOIN library_entries le ON le.identity_sub = es.identity_sub AND le.title_id = es.title_id
LEFT JOIN games g ON g.game_id = le.game_id
LEFT JOIN ps_plus_catalog_memberships m ON m.title_id = es.title_id
LEFT JOIN ps_plus_catalog_categories c ON c.category_id = m.category_id
WHERE es.identity_sub = %s
  AND es.reward_membership_type = %s
  AND es.active = false
  AND es.title_id IS NOT NULL
ORDER BY es.title_id, es.last_seen_at DESC
"""

CATEGORY_WALK_STATE_SQL: Final = """
SELECT c.category_id, c.tier, latest.completed_at, latest.distinct_products, previous.completed_at
FROM ps_plus_catalog_categories c
LEFT JOIN LATERAL (
    SELECT w.completed_at, w.distinct_products FROM ps_plus_catalog_walks w
    WHERE w.category_id = c.category_id AND w.completed_at IS NOT NULL AND w.stopped_reason IS NULL
    ORDER BY w.completed_at DESC LIMIT 1
) latest ON true
LEFT JOIN LATERAL (
    SELECT w.completed_at FROM ps_plus_catalog_walks w
    WHERE w.category_id = c.category_id AND w.completed_at IS NOT NULL AND w.stopped_reason IS NULL
    ORDER BY w.completed_at DESC OFFSET 1 LIMIT 1
) previous ON true
ORDER BY c.tier
"""


RECORD_MEMBERSHIP_SQL: Final = """
INSERT INTO ps_plus_catalog_memberships (
    title_id, category_id, store_product_id, classification,
    first_seen_walk_id, last_seen_walk_id, first_seen_at, last_seen_at, left_at, raw
)
VALUES (%s, %s, %s, %s, %s, %s, %s, %s, NULL, %s)
ON CONFLICT (title_id, category_id) DO UPDATE SET
    store_product_id = EXCLUDED.store_product_id,
    classification = EXCLUDED.classification,
    last_seen_walk_id = EXCLUDED.last_seen_walk_id,
    last_seen_at = EXCLUDED.last_seen_at,
    left_at = NULL,
    raw = EXCLUDED.raw
"""

COMPLETE_WALK_SQL: Final = """
UPDATE ps_plus_catalog_walks
SET completed_at = %s, reported_total = %s, distinct_products = %s
WHERE walk_id = %s
"""

MARK_DEPARTURES_SQL: Final = """
UPDATE ps_plus_catalog_memberships
SET left_at = %s
WHERE category_id = %s AND last_seen_walk_id <> %s AND left_at IS NULL
"""

STOP_WALK_SQL: Final = """
UPDATE ps_plus_catalog_walks
SET stopped_reason = %s, reported_total = %s, distinct_products = %s
WHERE walk_id = %s
"""

BEGIN_WALK_SQL: Final = "INSERT INTO ps_plus_catalog_walks (walk_id, category_id, started_at) VALUES (%s, %s, %s)"

LIST_CATEGORIES_SQL: Final = (
    "SELECT category_id, tier, locale, reporting_name_prefix FROM ps_plus_catalog_categories ORDER BY tier"
)

WALK_LOCK_SQL: Final = "SELECT pg_advisory_xact_lock(%s, hashtext(%s))"

LATEST_WALK_STARTED_AT_SQL: Final = "SELECT max(started_at) FROM ps_plus_catalog_walks"


@dataclass(frozen=True, slots=True)
class PsPlusCategory:
    category_id: str
    tier: PsPlusTier
    locale: str
    reporting_name_prefix: str


@dataclass(frozen=True, slots=True)
class PsPlusCategoryState:
    category_id: str
    tier: PsPlusTier
    walked_at: datetime | None
    total: int
    previous_completed_at: datetime | None


@dataclass(frozen=True, slots=True)
class PsPlusTitle:
    title_id: str
    game_id: str | None
    title: str | None
    tier: PsPlusTier | None
    platforms: tuple[str, ...]
    cover_image_url: str | None
    store_product_id: str | None
    since_at: datetime | None


@dataclass(frozen=True, slots=True)
class PsPlusRotationReport:
    catalog_walked_at: datetime | None
    since: datetime | None
    added: list[PsPlusTitle]
    leaving: list[PsPlusTitle]
    unclaimed: list[PsPlusTitle]
    lapsed: list[PsPlusTitle]
    categories: list[PsPlusCategoryState]


@dataclass(frozen=True, slots=True)
class PsPlusRotationSummary:
    catalog_walked_at: datetime | None
    unclaimed: int
    leaving: int


class PsPlusWalkWriter:
    def __init__(self, cursor: AsyncCursor[Any], category_id: str) -> None:
        self._cursor = cursor
        self._category_id = category_id

    async def begin(self, started_at: datetime) -> str:
        walk_id = str(uuid.uuid4())
        await self._cursor.execute(
            BEGIN_WALK_SQL,
            (walk_id, self._category_id, started_at),
        )
        return walk_id

    async def record_products(self, walk_id: str, products: Sequence[StoreProduct], seen_at: datetime) -> int:
        written = 0
        for product in products:
            if not product.np_title_id:
                continue
            await self._cursor.execute(
                RECORD_MEMBERSHIP_SQL,
                (
                    product.np_title_id,
                    self._category_id,
                    product.product_id,
                    product.classification,
                    walk_id,
                    walk_id,
                    seen_at,
                    seen_at,
                    Jsonb(dict(product.raw)),
                ),
            )
            written += 1
        return written

    async def complete(self, walk_id: str, completed_at: datetime, reported_total: int, distinct_products: int) -> None:
        await self._cursor.execute(
            COMPLETE_WALK_SQL,
            (completed_at, reported_total, distinct_products, walk_id),
        )

    async def mark_departures(self, walk_id: str, completed_at: datetime) -> int:
        await self._cursor.execute(
            MARK_DEPARTURES_SQL,
            (completed_at, self._category_id, walk_id),
        )
        return self._cursor.rowcount

    async def stop(
        self, walk_id: str, reason: WalkStoppedReason, reported_total: int | None, distinct_products: int
    ) -> None:
        await self._cursor.execute(
            STOP_WALK_SQL,
            (reason, reported_total, distinct_products, walk_id),
        )


class PsPlusRepository:
    def __init__(self, pool: AsyncConnectionPool) -> None:
        self._pool = pool

    async def list_categories(self) -> list[PsPlusCategory]:
        async with self._pool.connection() as conn, conn.cursor() as cur:
            await cur.execute(LIST_CATEGORIES_SQL)
            rows = await cur.fetchall()
        return [
            PsPlusCategory(str(category_id), PsPlusTier(tier), locale, prefix)
            for category_id, tier, locale, prefix in rows
        ]

    @asynccontextmanager
    async def walk(self, category_id: str) -> AsyncIterator[PsPlusWalkWriter]:
        async with self._pool.connection() as conn, conn.transaction(), conn.cursor() as cur:
            await cur.execute(
                WALK_LOCK_SQL,
                (PS_PLUS_WALK_ADVISORY_LOCK_CLASS, f"{WALK_LOCK_KEY_PREFIX}{category_id}"),
            )
            yield PsPlusWalkWriter(cur, category_id)

    async def latest_walk_started_at(self) -> datetime | None:
        async with self._pool.connection() as conn, conn.cursor() as cur:
            await cur.execute(LATEST_WALK_STARTED_AT_SQL)
            row = await cur.fetchone()
        if row is None:
            return None
        started_at: datetime | None
        (started_at,) = row
        return started_at

    async def category_states(self) -> list[PsPlusCategoryState]:
        async with self._pool.connection() as conn, conn.cursor() as cur:
            await cur.execute(CATEGORY_WALK_STATE_SQL)
            rows = await cur.fetchall()
        return [
            PsPlusCategoryState(
                category_id=str(category_id),
                tier=PsPlusTier(tier),
                walked_at=walked_at,
                total=int(total or 0),
                previous_completed_at=previous,
            )
            for category_id, tier, walked_at, total, previous in rows
        ]

    async def rotation_report(self, identity_sub: str) -> PsPlusRotationReport:
        categories = await self.category_states()
        catalog_walked_at = _latest(state.walked_at for state in categories)
        since = _earliest_only_when_no_value_is_missing(state.previous_completed_at for state in categories)
        async with self._pool.connection() as conn, conn.cursor() as cur:
            await cur.execute(UNCLAIMED_SQL, (identity_sub,))
            unclaimed = [_to_title(row) for row in await cur.fetchall()]
            added: list[PsPlusTitle] = []
            leaving: list[PsPlusTitle] = []
            if since is not None:
                await cur.execute(ADDED_SQL, (since,))
                added = [_to_title(row) for row in await cur.fetchall()]
                await cur.execute(LEAVING_SQL, (since, identity_sub, PS_PLUS_REWARD_MEMBERSHIP_TYPE))
                leaving = [_to_title(row) for row in await cur.fetchall()]
            await cur.execute(LAPSED_SQL, (identity_sub, PS_PLUS_REWARD_MEMBERSHIP_TYPE))
            lapsed = [_to_title(row) for row in await cur.fetchall()]
        return PsPlusRotationReport(
            catalog_walked_at=catalog_walked_at,
            since=since,
            added=added,
            leaving=leaving,
            unclaimed=unclaimed,
            lapsed=lapsed,
            categories=categories,
        )

    async def rotation_summary(self, identity_sub: str) -> PsPlusRotationSummary:
        report = await self.rotation_report(identity_sub)
        return PsPlusRotationSummary(
            catalog_walked_at=report.catalog_walked_at, unclaimed=len(report.unclaimed), leaving=len(report.leaving)
        )


def _latest(values: Any) -> datetime | None:
    present = [value for value in values if value is not None]
    return max(present) if present else None


def _earliest_only_when_no_value_is_missing(values: Iterable[datetime | None]) -> datetime | None:
    collected = list(values)
    present = [value for value in collected if value is not None]
    if not present or len(present) != len(collected):
        return None
    return min(present)


def _to_title(row: Sequence[Any]) -> PsPlusTitle:
    title_id, tier, store_product_id, node, since_at, game_id, canonical_title = row
    raw = node if isinstance(node, dict) else {}
    platforms = raw.get(PLATFORMS_KEY)
    return PsPlusTitle(
        title_id=str(title_id),
        game_id=str(game_id) if game_id is not None else None,
        title=canonical_title if canonical_title is not None else _named(raw.get(NAME_KEY)),
        tier=PsPlusTier(tier) if tier is not None else None,
        platforms=tuple(str(platform) for platform in platforms) if isinstance(platforms, list) else (),
        cover_image_url=cover_image_url(raw.get(MEDIA_KEY)),
        store_product_id=store_product_id,
        since_at=since_at,
    )


def _named(name: Any) -> str | None:
    if isinstance(name, str) and name.strip():
        return name
    return None
