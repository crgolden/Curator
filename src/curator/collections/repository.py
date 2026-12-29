from __future__ import annotations

import json
import secrets
from collections.abc import Sequence
from dataclasses import dataclass
from datetime import datetime
from enum import StrEnum
from typing import Any, Final

from psycopg_pool import AsyncConnectionPool

from curator.catalog.cover_art import SQUARE_COVER_ART_SQL
from curator.collections.collection_spec import CollectionSpec
from curator.collections.filter_predicate import FilterPredicate, parse_predicate, predicate_to_dict
from curator.collections.game_candidate import GameCandidate
from curator.page_sql import (
    CONDITION_SEPARATOR,
    GENRE_CONDITION,
    PAGE_WINDOW,
    SEARCH_PATTERN,
    TITLE_SEARCH_CONDITION,
    UNRESOLVED_LAST,
)
from curator.psn.title_platform import ConsolePlatform
from curator.query_params import NO_OFFSET, SQL_ORDER, SortDirection


class CollectionItemSortField(StrEnum):
    RANK = "rank"
    TITLE = "title"
    CRITICAL_SCORE = "critical_score"
    OC_SCORE = "oc_score"
    PSN_RATING = "psn_rating"


class StorageDeviceKind(StrEnum):
    M2 = "m2"
    USB = "usb"


VISIBILITY_PRIVATE: Final = "private"
VISIBILITY_UNLISTED: Final = "unlisted"
VISIBILITY_PUBLIC: Final = "public"
VISIBILITIES: Final = (VISIBILITY_PRIVATE, VISIBILITY_UNLISTED, VISIBILITY_PUBLIC)


FIRST_RANK: Final = 1


def storage_device_kind(value: str) -> StorageDeviceKind:
    return StorageDeviceKind(value)


_ITEM_SORT_COLUMNS: dict[CollectionItemSortField, str] = {
    CollectionItemSortField.RANK: "cdi.rank",
    CollectionItemSortField.TITLE: "g.canonical_title",
    CollectionItemSortField.CRITICAL_SCORE: "ge.critical_score",
    CollectionItemSortField.OC_SCORE: "ge.oc_score",
    CollectionItemSortField.PSN_RATING: "ge.psn_rating",
}

_ITEM_SELECT_COLUMNS = f"""cdi.game_id, cdi.rank, g.canonical_title, g.franchise, gen.name, ge.aaa_tier,
                       ge.critical_score, ge.oc_score, ge.psn_rating,
                       {SQUARE_COVER_ART_SQL} AS cover_image_url,
                       COALESCE(le.is_active, false) AS owner_has_access,
                       CASE WHEN cd.install_target_console_id IS NULL THEN NULL ELSE EXISTS (
                           SELECT 1 FROM console_installs ci
                           WHERE ci.console_id = cd.install_target_console_id
                             AND ci.game_id = cdi.game_id
                             AND ci.installed
                       ) END AS installed_on_target"""

STORAGE_DEVICES_INSTALLED_GAME_IDS_SQL: Final = """
                SELECT device_id, game_id FROM storage_device_installs
                WHERE device_id = ANY(%s::uuid[]) AND installed = true"""

OWNER_ENTRY_MATCH: Final = "le.identity_sub = cd.identity_sub"
_ITEM_BASE_FROM = f"""
                FROM collection_definition_items cdi
                JOIN collection_definitions cd ON cd.definition_id = cdi.definition_id
                JOIN games g ON g.game_id = cdi.game_id
                LEFT JOIN game_enrichment ge ON ge.game_id = g.game_id
                LEFT JOIN genres gen ON gen.genre_id = ge.genre_id
                LEFT JOIN library_entries le
                       ON le.game_id = cdi.game_id AND {OWNER_ENTRY_MATCH}"""


def _deduplicate(game_ids: tuple[str, ...]) -> list[str]:
    seen: set[str] = set()
    unique: list[str] = []
    for game_id in game_ids:
        if game_id not in seen:
            seen.add(game_id)
            unique.append(game_id)
    return unique


@dataclass(frozen=True, slots=True)
class UserConsole:
    console_id: str
    name: str
    platform: ConsolePlatform
    raw_capacity_gb: float
    update_buffer_gb: float
    routing_genres: tuple[str, ...]
    fill_order: int
    model: str | None = None

    @property
    def effective_capacity_gb(self) -> float:
        return self.raw_capacity_gb - self.update_buffer_gb


@dataclass(frozen=True, slots=True)
class StorageDevice:
    device_id: str
    identity_sub: str
    console_id: str | None
    name: str
    kind: StorageDeviceKind
    capacity_gb: float
    buffer_gb: float

    @property
    def effective_capacity_gb(self) -> float:
        return self.capacity_gb - self.buffer_gb


@dataclass(frozen=True, slots=True)
class MeasuredSize:
    game_id: str
    platform: ConsolePlatform
    size_gb: float
    recorded_by: str | None
    recorded_at: datetime


@dataclass(frozen=True, slots=True)
class CollectionDefinition:
    definition_id: str
    identity_sub: str
    name: str
    kind: str
    console_id: str | None
    genre_filter: tuple[str, ...]
    min_score: float | None
    aaa_tier_filter: str | None
    sort_order: str | None
    description: str | None = None
    include_inactive: bool = False
    min_percent_completed: int | None = None
    filter_predicate: FilterPredicate | None = None
    visibility: str = VISIBILITY_PRIVATE
    share_slug: str | None = None
    item_count: int = 0
    exclude_installed_on: tuple[str, ...] = ()
    install_target_console_id: str | None = None

    def to_spec(self) -> CollectionSpec:
        return CollectionSpec(
            kind=self.kind,
            console_id=self.console_id,
            genre_filter=self.genre_filter,
            min_score=self.min_score,
            aaa_tier_filter=self.aaa_tier_filter,
            sort_order=self.sort_order,
            include_inactive=self.include_inactive,
            min_percent_completed=self.min_percent_completed,
            filter_predicate=self.filter_predicate,
            exclude_installed_on=self.exclude_installed_on,
        )


@dataclass(frozen=True, slots=True)
class CollectionItem:
    game_id: str
    rank: int
    title: str
    franchise: str | None
    genre: str | None
    aaa_tier: str | None
    critical_score: float | None
    oc_score: float | None
    psn_rating: float | None
    cover_image_url: str | None
    owner_has_access: bool
    installed_on_target: bool | None = None


@dataclass(frozen=True, slots=True)
class RawCandidateRow:
    game_id: str
    title: str
    genre: str | None
    aaa_tier: str | None
    franchise: str | None
    critical_score: float | None
    oc_score: float | None
    psn_rating: float | None
    is_free_to_play: bool
    measured_size_gb: float | None
    np_communication_id: str | None = None
    percent_completed: int | None = None
    download_size_bytes: int | None = None


IS_FREE_TO_PLAY_SQL = """(
                           SELECT COALESCE(bool_or(pcc.price_is_free), false) FROM psn_catalog_cache pcc
                           WHERE pcc.game_id = g.game_id AND pcc.price_fetched_at IS NOT NULL
                       )"""

BROWSABLE_CANDIDATE_SQL = "AND (g.content_kind IS NULL OR g.content_kind = 'game')"


LIST_USER_CONSOLES_SQL: Final = """
                SELECT console_id, name, platform, raw_capacity_gb, update_buffer_gb, routing_genres,
                       fill_order, model
                FROM user_consoles WHERE identity_sub = %s ORDER BY fill_order
                """
CREATE_CONSOLE_SQL: Final = """
                INSERT INTO user_consoles
                    (identity_sub, name, platform, raw_capacity_gb, update_buffer_gb, routing_genres, fill_order, model)
                VALUES (%s, %s, %s, %s, %s, %s, %s, %s)
                RETURNING console_id
                """
GET_CONSOLE_SQL: Final = """
                SELECT console_id, name, platform, raw_capacity_gb, update_buffer_gb, routing_genres,
                       fill_order, model
                FROM user_consoles WHERE identity_sub = %s AND console_id = %s
                """
UPDATE_CONSOLE_SQL: Final = """
                UPDATE user_consoles
                SET name = %s, raw_capacity_gb = %s, update_buffer_gb = %s, routing_genres = %s,
                    fill_order = %s, updated_at = now()
                WHERE identity_sub = %s AND console_id = %s
                """
DELETE_CONSOLE_SQL: Final = "DELETE FROM user_consoles WHERE identity_sub = %s AND console_id = %s"
CREATE_STORAGE_DEVICE_SQL: Final = """
                INSERT INTO storage_devices (identity_sub, console_id, name, kind, capacity_gb, buffer_gb)
                VALUES (%s, %s, %s, %s, %s, %s)
                RETURNING device_id
                """
LIST_STORAGE_DEVICES_SQL: Final = """
                SELECT device_id, console_id, name, kind, capacity_gb, buffer_gb
                FROM storage_devices WHERE identity_sub = %s ORDER BY name
                """
GET_STORAGE_DEVICE_SQL: Final = """
                SELECT device_id, console_id, name, kind, capacity_gb, buffer_gb
                FROM storage_devices WHERE identity_sub = %s AND device_id = %s
                """
UPDATE_STORAGE_DEVICE_SQL: Final = """
                UPDATE storage_devices SET name = %s, capacity_gb = %s, buffer_gb = %s, updated_at = now()
                WHERE identity_sub = %s AND device_id = %s
                """
DELETE_STORAGE_DEVICE_SQL: Final = "DELETE FROM storage_devices WHERE identity_sub = %s AND device_id = %s"
SET_STORAGE_DEVICE_ATTACHMENT_SQL: Final = """
                UPDATE storage_devices SET console_id = %s, updated_at = now()
                WHERE identity_sub = %s AND device_id = %s
                """
SET_STORAGE_DEVICE_INSTALL_SQL: Final = """
                INSERT INTO storage_device_installs (device_id, game_id, installed, updated_at)
                VALUES (%s, %s, %s, now())
                ON CONFLICT (device_id, game_id) DO UPDATE SET
                    installed = EXCLUDED.installed,
                    updated_at = now()
                """
LIST_INSTALLED_GAME_IDS_SQL: Final = "SELECT game_id FROM console_installs WHERE console_id = %s AND installed = true"
LIST_STORAGE_DEVICE_INSTALLED_GAME_IDS_SQL: Final = (
    "SELECT game_id FROM storage_device_installs WHERE device_id = %s AND installed = true"
)
LIST_MEASURED_SIZES_SQL: Final = """
                SELECT game_id, platform, size_gb, recorded_by, recorded_at
                FROM game_measured_sizes WHERE game_id = %s ORDER BY platform
                """
UPSERT_MEASURED_SIZE_SQL: Final = """
                INSERT INTO game_measured_sizes (game_id, platform, size_gb, recorded_by, recorded_at)
                VALUES (%s, %s, %s, %s, now())
                ON CONFLICT (game_id, platform) DO UPDATE SET
                    size_gb = EXCLUDED.size_gb,
                    recorded_by = EXCLUDED.recorded_by,
                    recorded_at = now()
                RETURNING recorded_at
                """
LIST_PLATFORM_MEDIA_CEILINGS_SQL: Final = (
    "SELECT platform_id, media_ceiling_gb FROM platforms WHERE media_ceiling_gb IS NOT NULL"
)
USER_HAS_TROPHY_DATA_SQL: Final = (
    "SELECT EXISTS (SELECT 1 FROM library_entries WHERE identity_sub = %s AND trophy_percent_completed IS NOT NULL)"
)
SET_CONSOLE_INSTALL_SQL: Final = """
                INSERT INTO console_installs (console_id, game_id, installed, updated_at)
                VALUES (%s, %s, %s, now())
                ON CONFLICT (console_id, game_id) DO UPDATE SET
                    installed = EXCLUDED.installed,
                    updated_at = now()
                """
SAVE_DEFINITION_SQL: Final = """
                INSERT INTO collection_definitions
                    (identity_sub, name, description, kind, console_id, genre_filter, min_score,
                     aaa_tier_filter, sort_order, include_inactive, min_percent_completed, filter_predicate,
                     share_slug, exclude_installed_on, install_target_console_id)
                VALUES (%s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s)
                RETURNING definition_id
                """
INSERT_ITEMS_SQL: Final = """
                INSERT INTO collection_definition_items (definition_id, game_id, rank)
                VALUES (%s, %s, %s)
                """
EXISTING_GAME_IDS_SQL: Final = "SELECT game_id FROM games WHERE game_id = ANY(%s::uuid[])"
SET_DEFINITION_VISIBILITY_SQL: Final = (
    "UPDATE collection_definitions SET visibility = %s, updated_at = now() "
    "WHERE identity_sub = %s AND definition_id = %s"
)
LIST_DEFINITION_ITEMS_SQL: Final = f"""
                SELECT {_ITEM_SELECT_COLUMNS}
                {_ITEM_BASE_FROM}
                WHERE cdi.definition_id = %s
                ORDER BY cdi.rank
                """
LIST_CONSOLE_DEVICE_LINKS_SQL: Final = "SELECT device_id, console_id FROM console_device_links WHERE identity_sub = %s"
CLEAR_CONSOLE_DEVICE_LINKS_SQL: Final = (
    "DELETE FROM console_device_links WHERE identity_sub = %s AND (console_id = %s OR device_id = %s)"
)
INSERT_CONSOLE_DEVICE_LINK_SQL: Final = (
    "INSERT INTO console_device_links (identity_sub, console_id, device_id) VALUES (%s, %s, %s)"
)
UNLINK_CONSOLE_DEVICE_SQL: Final = "DELETE FROM console_device_links WHERE identity_sub = %s AND console_id = %s"
REMOVE_DEFINITION_ITEM_SQL: Final = "DELETE FROM collection_definition_items WHERE definition_id = %s AND game_id = %s"
UPDATE_DEFINITION_SQL: Final = """
                UPDATE collection_definitions
                SET name = %s, description = %s, updated_at = now()
                WHERE definition_id = %s
                """
RETARGET_INSTALL_CONSOLE_SQL: Final = """
                    UPDATE collection_definitions
                    SET install_target_console_id = %s, updated_at = now()
                    WHERE definition_id = %s
                    """
CLEAR_DEFINITION_ITEMS_SQL: Final = "DELETE FROM collection_definition_items WHERE definition_id = %s"
DELETE_DEFINITION_SQL: Final = "DELETE FROM collection_definitions WHERE identity_sub = %s AND definition_id = %s"
FOLLOW_COLLECTION_SQL: Final = """
                INSERT INTO collection_follows (follower_sub, definition_id) VALUES (%s, %s)
                ON CONFLICT (follower_sub, definition_id) DO NOTHING
                """
UNFOLLOW_COLLECTION_SQL: Final = "DELETE FROM collection_follows WHERE follower_sub = %s AND definition_id = %s"
IS_FOLLOWING_COLLECTION_SQL: Final = "SELECT 1 FROM collection_follows WHERE follower_sub = %s AND definition_id = %s"
COLLECTION_FOLLOWER_COUNT_SQL: Final = "SELECT count(*) FROM collection_follows WHERE definition_id = %s"
SAVE_RUN_SQL: Final = """
                INSERT INTO collection_runs (identity_sub, definition_id, spec_snapshot)
                VALUES (%s, %s, %s)
                RETURNING run_id
                """
INSERT_INCLUDED_RUN_ITEM_SQL: Final = """
                    INSERT INTO collection_items (run_id, game_id, included, rank, composite_score, rank_score, size_gb)
                    VALUES (%s, %s, true, %s, %s, %s, %s)
                    """
INSERT_EXCLUDED_RUN_ITEM_SQL: Final = """
                    INSERT INTO collection_items (run_id, game_id, included, composite_score, rank_score, size_gb)
                    VALUES (%s, %s, false, %s, %s, %s)
                    """
_DEFINITION_COLUMNS: Final = """
        cd.definition_id, cd.identity_sub, cd.name, cd.kind, cd.console_id, cd.genre_filter, cd.min_score,
        cd.aaa_tier_filter, cd.sort_order, cd.description, cd.include_inactive, cd.min_percent_completed,
        cd.filter_predicate, cd.visibility, cd.share_slug,
        (SELECT count(*) FROM collection_definition_items cdi WHERE cdi.definition_id = cd.definition_id),
        cd.exclude_installed_on, cd.install_target_console_id
    """
LIST_DEFINITIONS_SQL: Final = f"""
                SELECT {_DEFINITION_COLUMNS}
                FROM collection_definitions cd WHERE cd.identity_sub = %s ORDER BY cd.created_at DESC
                """
COUNT_DEFINITIONS_SQL: Final = "SELECT count(*) FROM collection_definitions WHERE identity_sub = %s"
PUBLIC_ONLY_CLAUSE: Final = " AND visibility = 'public'"
GET_DEFINITION_SQL: Final = f"""
                SELECT {_DEFINITION_COLUMNS}
                FROM collection_definitions cd WHERE cd.identity_sub = %s AND cd.definition_id = %s
                """
GET_DEFINITION_ANY_OWNER_SQL: Final = (
    f"SELECT {_DEFINITION_COLUMNS} FROM collection_definitions cd WHERE cd.definition_id = %s"
)
GET_DEFINITION_BY_SHARE_SLUG_SQL: Final = f"""
                SELECT {_DEFINITION_COLUMNS}
                FROM collection_definitions cd WHERE cd.share_slug = %s AND cd.visibility != 'private'
                """
LIST_FOLLOWED_COLLECTIONS_SQL: Final = f"""
                SELECT {_DEFINITION_COLUMNS}
                FROM collection_definitions cd
                JOIN collection_follows cf ON cf.definition_id = cd.definition_id
                WHERE cf.follower_sub = %s
                ORDER BY cf.created_at DESC
                """
DEFINITION_ITEM_CONDITION: Final = "cdi.definition_id = %s"
COUNT_DEFINITION_ITEMS_PREFIX: Final = "SELECT COUNT(*) " + _ITEM_BASE_FROM
COUNT_DEFINITION_ITEMS_SQL: Final = COUNT_DEFINITION_ITEMS_PREFIX + " WHERE {where_clause}"
ITEM_ORDER: Final = "ORDER BY {sort_column} {direction}"
RANK_TIEBREAK: Final = ", cdi.rank ASC"
LIST_DEFINITION_ITEMS_PAGE_SQL: Final = f"""
                SELECT {_ITEM_SELECT_COLUMNS}
                {_ITEM_BASE_FROM}
                WHERE {{where_clause}}
                {ITEM_ORDER}{UNRESOLVED_LAST}{RANK_TIEBREAK}
                {PAGE_WINDOW}
                """
PLATFORM_OWNED_CLAUSE: Final = """
                AND EXISTS (
                    SELECT 1 FROM library_entry_platforms lep
                    WHERE lep.identity_sub = le.identity_sub AND lep.game_id = le.game_id
                      AND lep.platform = %s
                )
            """
ACTIVE_ONLY_CLAUSE: Final = " AND le.is_active = true"
NOT_INSTALLED_ON_CLAUSE: Final = """
                AND NOT EXISTS (
                    SELECT 1 FROM console_installs ci
                    JOIN user_consoles uc ON uc.console_id = ci.console_id
                    WHERE ci.game_id = g.game_id AND ci.installed = true
                      AND uc.identity_sub = %s AND ci.console_id = ANY(%s)
                )
            """
BROWSABLE_CANDIDATE_CLAUSE: Final = " " + BROWSABLE_CANDIDATE_SQL
CLAUSE_SEPARATOR: Final = "\n"
COUNT_CANDIDATES_MISSING_TROPHY_DATA_SQL: Final = """
                SELECT count(*)
                FROM library_entries le
                JOIN games g ON g.game_id = le.game_id
                WHERE le.identity_sub = %s {clauses}
                  AND le.trophy_percent_completed IS NULL
                  AND NOT EXISTS (
                      SELECT 1 FROM library_exclusions lx
                      WHERE lx.identity_sub = le.identity_sub AND lx.game_id = g.game_id
                  )
                """
OWNED_SIZE_PLATFORM_SQL: Final = """CASE WHEN EXISTS (
                               SELECT 1 FROM library_entry_platforms owned
                               WHERE owned.identity_sub = le.identity_sub AND owned.game_id = le.game_id
                                 AND owned.platform = 'PS5'
                           ) THEN 'PS5' ELSE 'PS4' END"""
BOUND_SIZE_PLATFORM_SQL: Final = "%s"
MIN_COMPLETION_CLAUSE: Final = """
                AND (
                    le.trophy_percent_completed >= %s
                    OR NOT EXISTS (
                        SELECT 1 FROM library_entries probe
                        WHERE probe.identity_sub = le.identity_sub
                          AND probe.trophy_percent_completed IS NOT NULL
                    )
                )
            """
LIST_CANDIDATES_SQL: Final = f"""
                SELECT g.game_id, g.canonical_title, gen.name, ge.aaa_tier, g.franchise,
                       ge.critical_score, ge.oc_score, ge.psn_rating, {IS_FREE_TO_PLAY_SQL},
                       (
                           SELECT gms.size_gb FROM game_measured_sizes gms
                           WHERE gms.game_id = g.game_id
                             AND gms.platform = ({{size_platform}})
                       ) AS measured_size_gb,
                       le.np_communication_id, le.trophy_percent_completed,
                       (
                           SELECT gds.bytes FROM game_download_sizes gds
                           WHERE gds.game_id = g.game_id
                             AND gds.platform = ({{size_platform}})
                       ) AS download_size_bytes
                FROM library_entries le
                JOIN games g ON g.game_id = le.game_id
                LEFT JOIN game_enrichment ge ON ge.game_id = g.game_id
                LEFT JOIN genres gen ON gen.genre_id = ge.genre_id
                WHERE le.identity_sub = %s {{filter_clauses}} {{completion_clause}}
                  AND NOT EXISTS (
                      SELECT 1 FROM library_exclusions lx
                      WHERE lx.identity_sub = le.identity_sub AND lx.game_id = g.game_id
                  )
                ORDER BY g.canonical_title, g.game_id
                """
SHARE_SLUG_BYTES: Final = 9
DEFAULT_PAGE_LIMIT: Final = 50


def _optional_text(value: Any) -> str | None:
    return None if value is None else str(value)


def _optional_number(value: Any) -> float | None:
    return None if value is None else float(value)


def _user_console(row: Sequence[Any]) -> UserConsole:
    console_id, name, platform, raw_capacity_gb, update_buffer_gb, routing_genres, fill_order, model = row
    return UserConsole(
        console_id=str(console_id),
        name=name,
        platform=platform,
        raw_capacity_gb=float(raw_capacity_gb),
        update_buffer_gb=float(update_buffer_gb),
        routing_genres=tuple(routing_genres or ()),
        fill_order=fill_order,
        model=model,
    )


def _storage_device(identity_sub: str, row: Sequence[Any]) -> StorageDevice:
    device_id, console_id, name, kind, capacity_gb, buffer_gb = row
    return StorageDevice(
        device_id=str(device_id),
        identity_sub=identity_sub,
        console_id=_optional_text(console_id),
        name=name,
        kind=kind,
        capacity_gb=float(capacity_gb),
        buffer_gb=float(buffer_gb),
    )


def _measured_size(row: Sequence[Any]) -> MeasuredSize:
    game_id, platform, size_gb, recorded_by, recorded_at = row
    return MeasuredSize(
        game_id=str(game_id),
        platform=platform,
        size_gb=float(size_gb),
        recorded_by=_optional_text(recorded_by),
        recorded_at=recorded_at,
    )


def _candidate(row: Sequence[Any]) -> RawCandidateRow:
    (
        game_id,
        title,
        genre,
        aaa_tier,
        franchise,
        critical_score,
        oc_score,
        psn_rating,
        is_free_to_play,
        measured_size_gb,
        np_communication_id,
        percent_completed,
        download_size_bytes,
    ) = row
    return RawCandidateRow(
        game_id=str(game_id),
        title=title,
        genre=genre,
        aaa_tier=aaa_tier,
        franchise=franchise,
        critical_score=critical_score,
        oc_score=oc_score,
        psn_rating=psn_rating,
        is_free_to_play=is_free_to_play,
        measured_size_gb=measured_size_gb,
        np_communication_id=np_communication_id,
        percent_completed=percent_completed,
        download_size_bytes=download_size_bytes,
    )


def _item(row: Sequence[Any]) -> CollectionItem:
    (
        game_id,
        rank,
        title,
        franchise,
        genre,
        aaa_tier,
        critical_score,
        oc_score,
        psn_rating,
        cover_image_url,
        owner_has_access,
        installed_on_target,
    ) = row
    return CollectionItem(
        game_id=str(game_id),
        rank=rank,
        title=title,
        franchise=franchise,
        genre=genre,
        aaa_tier=aaa_tier,
        critical_score=_optional_number(critical_score),
        oc_score=_optional_number(oc_score),
        psn_rating=_optional_number(psn_rating),
        cover_image_url=cover_image_url,
        owner_has_access=bool(owner_has_access),
        installed_on_target=None if installed_on_target is None else bool(installed_on_target),
    )


def _definition(row: Sequence[Any]) -> CollectionDefinition:
    (
        definition_id,
        identity_sub,
        name,
        kind,
        console_id,
        genre_filter,
        min_score,
        aaa_tier_filter,
        sort_order,
        description,
        include_inactive,
        min_percent_completed,
        filter_predicate,
        visibility,
        share_slug,
        item_count,
        exclude_installed_on,
        install_target_console_id,
    ) = row
    return CollectionDefinition(
        definition_id=str(definition_id),
        identity_sub=str(identity_sub),
        name=name,
        kind=kind,
        console_id=_optional_text(console_id),
        genre_filter=tuple(genre_filter or ()),
        min_score=_optional_number(min_score),
        aaa_tier_filter=aaa_tier_filter,
        sort_order=sort_order,
        description=description,
        include_inactive=bool(include_inactive),
        min_percent_completed=min_percent_completed,
        filter_predicate=None if filter_predicate is None else parse_predicate(filter_predicate),
        visibility=visibility,
        share_slug=share_slug,
        item_count=item_count,
        exclude_installed_on=tuple(exclude_installed_on or ()),
        install_target_console_id=_optional_text(install_target_console_id),
    )


class CollectionsRepository:
    def __init__(self, pool: AsyncConnectionPool) -> None:
        self._pool = pool

    async def list_user_consoles(self, identity_sub: str) -> list[UserConsole]:
        async with self._pool.connection() as conn, conn.cursor() as cur:
            await cur.execute(
                LIST_USER_CONSOLES_SQL,
                (identity_sub,),
            )
            rows = await cur.fetchall()
        return [_user_console(row) for row in rows]

    async def create_console(
        self,
        identity_sub: str,
        *,
        name: str,
        platform: ConsolePlatform,
        raw_capacity_gb: float,
        update_buffer_gb: float = 0.0,
        routing_genres: tuple[str, ...] = (),
        fill_order: int = 0,
        model: str | None = None,
    ) -> UserConsole:
        async with self._pool.connection() as conn, conn.cursor() as cur:
            await cur.execute(
                CREATE_CONSOLE_SQL,
                (
                    identity_sub,
                    name,
                    platform,
                    raw_capacity_gb,
                    update_buffer_gb,
                    list(routing_genres),
                    fill_order,
                    model,
                ),
            )
            row = await cur.fetchone()
        assert row is not None
        return UserConsole(
            console_id=str(row[0]),
            name=name,
            platform=platform,
            raw_capacity_gb=raw_capacity_gb,
            update_buffer_gb=update_buffer_gb,
            routing_genres=routing_genres,
            fill_order=fill_order,
            model=model,
        )

    async def get_console(self, identity_sub: str, console_id: str) -> UserConsole | None:
        async with self._pool.connection() as conn, conn.cursor() as cur:
            await cur.execute(
                GET_CONSOLE_SQL,
                (identity_sub, console_id),
            )
            row = await cur.fetchone()
        return None if row is None else _user_console(row)

    async def update_console(
        self,
        identity_sub: str,
        console_id: str,
        *,
        name: str | None = None,
        raw_capacity_gb: float | None = None,
        update_buffer_gb: float | None = None,
        routing_genres: tuple[str, ...] | None = None,
        fill_order: int | None = None,
    ) -> UserConsole | None:
        existing = await self.get_console(identity_sub, console_id)
        if existing is None:
            return None
        async with self._pool.connection() as conn, conn.cursor() as cur:
            await cur.execute(
                UPDATE_CONSOLE_SQL,
                (
                    existing.name if name is None else name,
                    existing.raw_capacity_gb if raw_capacity_gb is None else raw_capacity_gb,
                    existing.update_buffer_gb if update_buffer_gb is None else update_buffer_gb,
                    list(existing.routing_genres if routing_genres is None else routing_genres),
                    existing.fill_order if fill_order is None else fill_order,
                    identity_sub,
                    console_id,
                ),
            )
        return await self.get_console(identity_sub, console_id)

    async def delete_console(self, identity_sub: str, console_id: str) -> bool:
        async with self._pool.connection() as conn, conn.cursor() as cur:
            await cur.execute(
                DELETE_CONSOLE_SQL,
                (identity_sub, console_id),
            )
            return cur.rowcount > 0

    async def create_storage_device(
        self,
        identity_sub: str,
        *,
        name: str,
        kind: StorageDeviceKind,
        capacity_gb: float,
        buffer_gb: float = 0.0,
        console_id: str | None = None,
    ) -> StorageDevice:
        async with self._pool.connection() as conn, conn.cursor() as cur:
            await cur.execute(
                CREATE_STORAGE_DEVICE_SQL,
                (identity_sub, console_id, name, kind, capacity_gb, buffer_gb),
            )
            row = await cur.fetchone()
        assert row is not None
        return StorageDevice(
            device_id=str(row[0]),
            identity_sub=identity_sub,
            console_id=console_id,
            name=name,
            kind=kind,
            capacity_gb=capacity_gb,
            buffer_gb=buffer_gb,
        )

    async def list_storage_devices(self, identity_sub: str) -> list[StorageDevice]:
        async with self._pool.connection() as conn, conn.cursor() as cur:
            await cur.execute(
                LIST_STORAGE_DEVICES_SQL,
                (identity_sub,),
            )
            rows = await cur.fetchall()
        return [_storage_device(identity_sub, row) for row in rows]

    async def get_storage_device(self, identity_sub: str, device_id: str) -> StorageDevice | None:
        async with self._pool.connection() as conn, conn.cursor() as cur:
            await cur.execute(
                GET_STORAGE_DEVICE_SQL,
                (identity_sub, device_id),
            )
            row = await cur.fetchone()
        return None if row is None else _storage_device(identity_sub, row)

    async def update_storage_device(
        self,
        identity_sub: str,
        device_id: str,
        *,
        name: str | None = None,
        capacity_gb: float | None = None,
        buffer_gb: float | None = None,
    ) -> StorageDevice | None:
        existing = await self.get_storage_device(identity_sub, device_id)
        if existing is None:
            return None
        async with self._pool.connection() as conn, conn.cursor() as cur:
            await cur.execute(
                UPDATE_STORAGE_DEVICE_SQL,
                (
                    existing.name if name is None else name,
                    existing.capacity_gb if capacity_gb is None else capacity_gb,
                    existing.buffer_gb if buffer_gb is None else buffer_gb,
                    identity_sub,
                    device_id,
                ),
            )
        return await self.get_storage_device(identity_sub, device_id)

    async def delete_storage_device(self, identity_sub: str, device_id: str) -> bool:
        async with self._pool.connection() as conn, conn.cursor() as cur:
            await cur.execute(
                DELETE_STORAGE_DEVICE_SQL,
                (identity_sub, device_id),
            )
            return cur.rowcount > 0

    async def set_storage_device_attachment(
        self, identity_sub: str, device_id: str, console_id: str | None
    ) -> StorageDevice | None:
        async with self._pool.connection() as conn, conn.cursor() as cur:
            await cur.execute(
                SET_STORAGE_DEVICE_ATTACHMENT_SQL,
                (console_id, identity_sub, device_id),
            )
        return await self.get_storage_device(identity_sub, device_id)

    async def set_storage_device_install(self, device_id: str, game_id: str, installed: bool) -> None:
        async with self._pool.connection() as conn, conn.cursor() as cur:
            await cur.execute(
                SET_STORAGE_DEVICE_INSTALL_SQL,
                (device_id, game_id, installed),
            )

    async def list_installed_game_ids(self, console_id: str) -> set[str]:
        async with self._pool.connection() as conn, conn.cursor() as cur:
            await cur.execute(LIST_INSTALLED_GAME_IDS_SQL, (console_id,))
            rows = await cur.fetchall()
        return {str(row[0]) for row in rows}

    async def list_installed_game_ids_by_storage_device(self, device_ids: Sequence[str]) -> dict[str, set[str]]:
        if not device_ids:
            return {}
        installed: dict[str, set[str]] = {device_id: set() for device_id in device_ids}
        async with self._pool.connection() as conn, conn.cursor() as cur:
            await cur.execute(STORAGE_DEVICES_INSTALLED_GAME_IDS_SQL, (list(device_ids),))
            rows = await cur.fetchall()
        for device_id, game_id in rows:
            installed[str(device_id)].add(str(game_id))
        return installed

    async def list_storage_device_installed_game_ids(self, device_id: str) -> set[str]:
        async with self._pool.connection() as conn, conn.cursor() as cur:
            await cur.execute(
                LIST_STORAGE_DEVICE_INSTALLED_GAME_IDS_SQL,
                (device_id,),
            )
            rows = await cur.fetchall()
        return {str(row[0]) for row in rows}

    async def list_measured_sizes(self, game_id: str) -> list[MeasuredSize]:
        async with self._pool.connection() as conn, conn.cursor() as cur:
            await cur.execute(
                LIST_MEASURED_SIZES_SQL,
                (game_id,),
            )
            rows = await cur.fetchall()
        return [_measured_size(row) for row in rows]

    async def upsert_measured_size(
        self, game_id: str, platform: ConsolePlatform, size_gb: float, recorded_by: str
    ) -> MeasuredSize:
        async with self._pool.connection() as conn, conn.cursor() as cur:
            await cur.execute(
                UPSERT_MEASURED_SIZE_SQL,
                (game_id, platform, size_gb, recorded_by),
            )
            row = await cur.fetchone()
        assert row is not None
        return MeasuredSize(
            game_id=game_id, platform=platform, size_gb=size_gb, recorded_by=recorded_by, recorded_at=row[0]
        )

    async def list_platform_media_ceilings(self) -> dict[str, float]:
        async with self._pool.connection() as conn, conn.cursor() as cur:
            await cur.execute(LIST_PLATFORM_MEDIA_CEILINGS_SQL)
            rows = await cur.fetchall()
        return {str(row[0]): float(row[1]) for row in rows}

    async def user_has_trophy_data(self, identity_sub: str) -> bool:
        async with self._pool.connection() as conn, conn.cursor() as cur:
            await cur.execute(
                USER_HAS_TROPHY_DATA_SQL,
                (identity_sub,),
            )
            row = await cur.fetchone()
        return bool(row[0]) if row is not None else False

    async def count_candidates_missing_trophy_data(
        self,
        identity_sub: str,
        *,
        platform: ConsolePlatform | None = None,
        include_inactive: bool = False,
        exclude_installed_on: Sequence[str] | None = None,
        include_non_games: bool = False,
    ) -> int:
        clauses, params = self._candidate_filters(
            identity_sub,
            platform=platform,
            include_inactive=include_inactive,
            exclude_installed_on=exclude_installed_on,
            include_non_games=include_non_games,
        )
        async with self._pool.connection() as conn, conn.cursor() as cur:
            await cur.execute(COUNT_CANDIDATES_MISSING_TROPHY_DATA_SQL.format(clauses=clauses), tuple(params))
            row = await cur.fetchone()
        return int(row[0]) if row is not None else 0

    @staticmethod
    def _candidate_filters(
        identity_sub: str,
        *,
        platform: ConsolePlatform | None,
        include_inactive: bool,
        exclude_installed_on: Sequence[str] | None,
        include_non_games: bool,
    ) -> tuple[str, list[Any]]:
        params: list[Any] = [identity_sub]
        clauses: list[str] = []
        if platform is not None:
            clauses.append(PLATFORM_OWNED_CLAUSE)
            params.append(platform)
        if not include_inactive:
            clauses.append(ACTIVE_ONLY_CLAUSE)
        if exclude_installed_on:
            clauses.append(NOT_INSTALLED_ON_CLAUSE)
            params.append(identity_sub)
            params.append(list(exclude_installed_on))
        if not include_non_games:
            clauses.append(BROWSABLE_CANDIDATE_CLAUSE)
        return CLAUSE_SEPARATOR.join(clauses), params

    async def list_candidates(
        self,
        identity_sub: str,
        *,
        platform: ConsolePlatform | None = None,
        include_inactive: bool = False,
        min_percent_completed: int | None = None,
        exclude_installed_on: Sequence[str] | None = None,
        include_non_games: bool = False,
    ) -> list[RawCandidateRow]:
        size_platform_sql = OWNED_SIZE_PLATFORM_SQL
        params: list[Any] = []
        if platform is not None:
            size_platform_sql = BOUND_SIZE_PLATFORM_SQL
            params.append(platform)
            params.append(platform)
        filter_clauses, filter_params = self._candidate_filters(
            identity_sub,
            platform=platform,
            include_inactive=include_inactive,
            exclude_installed_on=exclude_installed_on,
            include_non_games=include_non_games,
        )
        params.extend(filter_params)

        completion_clauses: list[str] = []
        if min_percent_completed is not None:
            completion_clauses.append(MIN_COMPLETION_CLAUSE)
            params.append(min_percent_completed)
        completion_clause = CLAUSE_SEPARATOR.join(completion_clauses)
        sql = LIST_CANDIDATES_SQL.format(
            size_platform=size_platform_sql, filter_clauses=filter_clauses, completion_clause=completion_clause
        )

        async with self._pool.connection() as conn, conn.cursor() as cur:
            await cur.execute(sql, tuple(params))
            rows = await cur.fetchall()
        return [_candidate(row) for row in rows]

    async def set_console_install(self, console_id: str, game_id: str, installed: bool) -> None:
        async with self._pool.connection() as conn, conn.cursor() as cur:
            await cur.execute(
                SET_CONSOLE_INSTALL_SQL,
                (console_id, game_id, installed),
            )

    async def save_definition(
        self,
        identity_sub: str,
        name: str,
        spec: CollectionSpec,
        *,
        description: str | None = None,
        game_ids: tuple[str, ...] = (),
        install_target_console_id: str | None = None,
    ) -> str:
        share_slug = secrets.token_urlsafe(SHARE_SLUG_BYTES)
        async with self._pool.connection() as conn, conn.cursor() as cur:
            await cur.execute(
                SAVE_DEFINITION_SQL,
                (
                    identity_sub,
                    name,
                    description,
                    spec.kind,
                    spec.console_id,
                    list(spec.genre_filter),
                    spec.min_score,
                    spec.aaa_tier_filter,
                    spec.sort_order,
                    spec.include_inactive,
                    spec.min_percent_completed,
                    json.dumps(predicate_to_dict(spec.filter_predicate)) if spec.filter_predicate is not None else None,
                    share_slug,
                    list(spec.exclude_installed_on),
                    install_target_console_id,
                ),
            )
            row = await cur.fetchone()
            assert row is not None
            definition_id = str(row[0])
            await self._insert_items(cur, definition_id, game_ids)
        return definition_id

    @staticmethod
    async def _insert_items(cur: Any, definition_id: str, game_ids: tuple[str, ...]) -> None:
        for rank, game_id in enumerate(_deduplicate(game_ids), start=FIRST_RANK):
            await cur.execute(
                INSERT_ITEMS_SQL,
                (definition_id, game_id, rank),
            )

    async def existing_game_ids(self, game_ids: tuple[str, ...]) -> set[str]:
        if not game_ids:
            return set()
        async with self._pool.connection() as conn, conn.cursor() as cur:
            await cur.execute(EXISTING_GAME_IDS_SQL, (list(game_ids),))
            rows = await cur.fetchall()
        return {str(row[0]) for row in rows}

    async def list_definitions(self, identity_sub: str) -> list[CollectionDefinition]:
        async with self._pool.connection() as conn, conn.cursor() as cur:
            await cur.execute(LIST_DEFINITIONS_SQL, (identity_sub,))
            rows = await cur.fetchall()
        return [_definition(row) for row in rows]

    async def count_definitions(self, identity_sub: str, *, public_only: bool = False) -> int:
        sql = COUNT_DEFINITIONS_SQL
        if public_only:
            sql += PUBLIC_ONLY_CLAUSE
        async with self._pool.connection() as conn, conn.cursor() as cur:
            await cur.execute(sql, (identity_sub,))
            row = await cur.fetchone()
        return int(row[0]) if row is not None else 0

    async def get_definition(self, identity_sub: str, definition_id: str) -> CollectionDefinition | None:
        async with self._pool.connection() as conn, conn.cursor() as cur:
            await cur.execute(GET_DEFINITION_SQL, (identity_sub, definition_id))
            row = await cur.fetchone()
        return None if row is None else _definition(row)

    async def get_definition_any_owner(self, definition_id: str) -> CollectionDefinition | None:
        async with self._pool.connection() as conn, conn.cursor() as cur:
            await cur.execute(GET_DEFINITION_ANY_OWNER_SQL, (definition_id,))
            row = await cur.fetchone()
        return None if row is None else _definition(row)

    async def get_definition_by_share_slug(self, share_slug: str) -> CollectionDefinition | None:
        async with self._pool.connection() as conn, conn.cursor() as cur:
            await cur.execute(GET_DEFINITION_BY_SHARE_SLUG_SQL, (share_slug,))
            row = await cur.fetchone()
        return None if row is None else _definition(row)

    async def set_definition_visibility(
        self, identity_sub: str, definition_id: str, visibility: str
    ) -> CollectionDefinition | None:
        async with self._pool.connection() as conn, conn.cursor() as cur:
            await cur.execute(
                SET_DEFINITION_VISIBILITY_SQL,
                (visibility, identity_sub, definition_id),
            )
        return await self.get_definition(identity_sub, definition_id)

    async def list_definition_items(self, definition_id: str) -> list[CollectionItem]:
        async with self._pool.connection() as conn, conn.cursor() as cur:
            await cur.execute(
                LIST_DEFINITION_ITEMS_SQL,
                (definition_id,),
            )
            rows = await cur.fetchall()
        return [_item(row) for row in rows]

    async def list_definition_items_page(
        self,
        definition_id: str,
        *,
        search: str | None = None,
        genre: str | None = None,
        sort: CollectionItemSortField = CollectionItemSortField.RANK,
        sort_dir: SortDirection = SortDirection.ASC,
        limit: int = DEFAULT_PAGE_LIMIT,
        offset: int = NO_OFFSET,
    ) -> tuple[list[CollectionItem], int]:
        conditions = [DEFINITION_ITEM_CONDITION]
        params: list[Any] = [definition_id]
        if search:
            conditions.append(TITLE_SEARCH_CONDITION)
            params.append(SEARCH_PATTERN.format(search))
        if genre:
            conditions.append(GENRE_CONDITION)
            params.append(genre)
        where_clause = CONDITION_SEPARATOR.join(conditions)
        page_sql = LIST_DEFINITION_ITEMS_PAGE_SQL.format(
            where_clause=where_clause, sort_column=_ITEM_SORT_COLUMNS[sort], direction=SQL_ORDER[sort_dir]
        )

        async with self._pool.connection() as conn, conn.cursor() as cur:
            await cur.execute(COUNT_DEFINITION_ITEMS_SQL.format(where_clause=where_clause), tuple(params))
            count_row = await cur.fetchone()
            assert count_row is not None
            total = count_row[0]

            await cur.execute(page_sql, (*params, limit, offset))
            rows = await cur.fetchall()
        return [_item(row) for row in rows], total

    async def list_console_device_links(self, identity_sub: str) -> dict[str, str]:
        async with self._pool.connection() as conn, conn.cursor() as cur:
            await cur.execute(LIST_CONSOLE_DEVICE_LINKS_SQL, (identity_sub,))
            rows = await cur.fetchall()
        return {device_id: str(console_id) for device_id, console_id in rows}

    async def link_console_device(self, identity_sub: str, console_id: str, device_id: str) -> None:
        async with self._pool.connection() as conn, conn.cursor() as cur:
            await cur.execute(CLEAR_CONSOLE_DEVICE_LINKS_SQL, (identity_sub, console_id, device_id))
            await cur.execute(INSERT_CONSOLE_DEVICE_LINK_SQL, (identity_sub, console_id, device_id))

    async def unlink_console_device(self, identity_sub: str, console_id: str) -> bool:
        async with self._pool.connection() as conn, conn.cursor() as cur:
            await cur.execute(
                UNLINK_CONSOLE_DEVICE_SQL,
                (identity_sub, console_id),
            )
            return bool(cur.rowcount)

    async def remove_definition_item(self, definition_id: str, game_id: str) -> bool:
        async with self._pool.connection() as conn, conn.cursor() as cur:
            await cur.execute(
                REMOVE_DEFINITION_ITEM_SQL,
                (definition_id, game_id),
            )
            return bool(cur.rowcount)

    async def update_definition(
        self,
        definition_id: str,
        *,
        name: str,
        description: str | None,
        game_ids: tuple[str, ...] | None = None,
        install_target_console_id: str | None = None,
        retarget_install_console: bool = False,
    ) -> None:
        async with self._pool.connection() as conn, conn.cursor() as cur:
            await cur.execute(
                UPDATE_DEFINITION_SQL,
                (name, description, definition_id),
            )
            if retarget_install_console:
                await cur.execute(RETARGET_INSTALL_CONSOLE_SQL, (install_target_console_id, definition_id))
            if game_ids is not None:
                await cur.execute(CLEAR_DEFINITION_ITEMS_SQL, (definition_id,))
                await self._insert_items(cur, definition_id, game_ids)

    async def delete_definition(self, identity_sub: str, definition_id: str) -> bool:
        async with self._pool.connection() as conn, conn.cursor() as cur:
            await cur.execute(
                DELETE_DEFINITION_SQL,
                (identity_sub, definition_id),
            )
            return cur.rowcount > 0

    async def follow_collection(self, follower_sub: str, definition_id: str) -> None:
        async with self._pool.connection() as conn, conn.cursor() as cur:
            await cur.execute(
                FOLLOW_COLLECTION_SQL,
                (follower_sub, definition_id),
            )

    async def unfollow_collection(self, follower_sub: str, definition_id: str) -> bool:
        async with self._pool.connection() as conn, conn.cursor() as cur:
            await cur.execute(
                UNFOLLOW_COLLECTION_SQL,
                (follower_sub, definition_id),
            )
            return cur.rowcount > 0

    async def is_following_collection(self, follower_sub: str, definition_id: str) -> bool:
        async with self._pool.connection() as conn, conn.cursor() as cur:
            await cur.execute(
                IS_FOLLOWING_COLLECTION_SQL,
                (follower_sub, definition_id),
            )
            row = await cur.fetchone()
        return row is not None

    async def collection_follower_count(self, definition_id: str) -> int:
        async with self._pool.connection() as conn, conn.cursor() as cur:
            await cur.execute(COLLECTION_FOLLOWER_COUNT_SQL, (definition_id,))
            row = await cur.fetchone()
        assert row is not None
        return int(row[0])

    async def list_followed_collections(self, follower_sub: str) -> list[CollectionDefinition]:
        async with self._pool.connection() as conn, conn.cursor() as cur:
            await cur.execute(LIST_FOLLOWED_COLLECTIONS_SQL, (follower_sub,))
            rows = await cur.fetchall()
        return [_definition(row) for row in rows]

    async def save_run(
        self,
        identity_sub: str,
        definition_id: str | None,
        spec_snapshot: dict[str, Any],
        included: list[GameCandidate],
        excluded: list[GameCandidate],
    ) -> str:
        async with self._pool.connection() as conn, conn.cursor() as cur:
            await cur.execute(
                SAVE_RUN_SQL,
                (identity_sub, definition_id, json.dumps(spec_snapshot)),
            )
            row = await cur.fetchone()
            assert row is not None
            run_id = str(row[0])

            for rank, candidate in enumerate(included, start=FIRST_RANK):
                await cur.execute(
                    INSERT_INCLUDED_RUN_ITEM_SQL,
                    (
                        run_id,
                        candidate.game_id,
                        rank,
                        candidate.composite_score,
                        candidate.rank_score,
                        candidate.size_gb,
                    ),
                )
            for candidate in excluded:
                await cur.execute(
                    INSERT_EXCLUDED_RUN_ITEM_SQL,
                    (run_id, candidate.game_id, candidate.composite_score, candidate.rank_score, candidate.size_gb),
                )
        return run_id
