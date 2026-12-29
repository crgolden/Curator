from __future__ import annotations

from collections.abc import Sequence
from dataclasses import dataclass
from enum import StrEnum
from typing import Any, Final

from psycopg import AsyncCursor
from psycopg_pool import AsyncConnectionPool

from curator.catalog.cover_art import SQUARE_COVER_ART_SQL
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


class LibrarySortField(StrEnum):
    TITLE = "title"
    GENRE = "genre"
    RAWG_RATING = "rawg_rating"
    OPENCRITIC_RATING = "opencritic_rating"
    PSN_RATING = "psn_rating"
    PERCENT_COMPLETED = "percent_completed"


class HiddenFilter(StrEnum):
    EXCLUDE = "exclude"
    ONLY = "only"


class TrophyMatch(StrEnum):
    MATCHED = "matched"
    UNMATCHED = "unmatched"
    NOT_ATTEMPTED = "not_attempted"


class _ViewColumn(StrEnum):
    GAME_ID = "game_id"
    TITLE = "title"
    GENRE = "genre"
    RAWG_RATING = "rawg_rating"
    OPENCRITIC_RATING = "opencritic_rating"
    PSN_RATING = "psn_rating"
    PSN_PRODUCT_ID = "psn_product_id"
    RAWG_ENRICHED = "rawg_enriched"
    OPENCRITIC_ENRICHED = "opencritic_enriched"
    PSN_ENRICHED = "psn_enriched"
    IS_ACTIVE = "is_active"
    NP_COMMUNICATION_ID = "np_communication_id"
    PERCENT_COMPLETED = "percent_completed"
    SOURCE = "source"
    COVER_IMAGE_URL = "cover_image_url"
    PLATFORMS = "platforms"
    TROPHY_MATCH_ATTEMPTED_AT = "trophy_match_attempted_at"


LIBRARY_SOURCE_PSN: Final = "psn"

HIDDEN_REASON: Final = "hidden"

DEFAULT_PAGE_LIMIT: Final = 20

HIDDEN_CONDITION: Final = """EXISTS (
                SELECT 1 FROM library_exclusions lx
                WHERE lx.identity_sub = le.identity_sub AND lx.game_id = le.game_id
            )"""
HIDDEN_CONDITIONS: Final = {
    HiddenFilter.EXCLUDE: "NOT " + HIDDEN_CONDITION,
    HiddenFilter.ONLY: HIDDEN_CONDITION,
}

_SORT_COLUMNS: dict[LibrarySortField, str] = {
    LibrarySortField.TITLE: "g.canonical_title",
    LibrarySortField.GENRE: "gen.name",
    LibrarySortField.RAWG_RATING: "ge.critical_score",
    LibrarySortField.OPENCRITIC_RATING: "ge.oc_score",
    LibrarySortField.PSN_RATING: "ge.psn_rating",
    LibrarySortField.PERCENT_COMPLETED: "le.trophy_percent_completed",
}

PLATFORM_ORDER: Final = "ORDER BY p.sort_order"
_OWNED_PLATFORMS_SQL: Final = f"""(
                           SELECT COALESCE(array_agg(p.platform_id {PLATFORM_ORDER}), ARRAY[]::text[])
                           FROM library_entry_platforms lep
                           JOIN platforms p ON p.platform_id = lep.platform
                           WHERE lep.identity_sub = le.identity_sub AND lep.game_id = le.game_id
                       )"""

PSN_ENRICHED_SQL: Final = "COALESCE(ge.psn_enriched, false)"

_LIBRARY_VIEW_COLUMNS: tuple[tuple[_ViewColumn, str], ...] = (
    (_ViewColumn.GAME_ID, "g.game_id"),
    (_ViewColumn.TITLE, "g.canonical_title"),
    (_ViewColumn.GENRE, "gen.name"),
    (_ViewColumn.RAWG_RATING, "ge.critical_score"),
    (_ViewColumn.OPENCRITIC_RATING, "ge.oc_score"),
    (_ViewColumn.PSN_RATING, "ge.psn_rating"),
    (_ViewColumn.PSN_PRODUCT_ID, "le.product_id"),
    (_ViewColumn.RAWG_ENRICHED, "COALESCE(ge.rawg_enriched, false)"),
    (_ViewColumn.OPENCRITIC_ENRICHED, "COALESCE(ge.opencritic_enriched, false)"),
    (_ViewColumn.PSN_ENRICHED, PSN_ENRICHED_SQL),
    (_ViewColumn.IS_ACTIVE, "le.is_active"),
    (_ViewColumn.NP_COMMUNICATION_ID, "le.np_communication_id"),
    (_ViewColumn.PERCENT_COMPLETED, "le.trophy_percent_completed"),
    (_ViewColumn.SOURCE, "le.source"),
    (_ViewColumn.COVER_IMAGE_URL, SQUARE_COVER_ART_SQL),
    (_ViewColumn.PLATFORMS, _OWNED_PLATFORMS_SQL),
    (_ViewColumn.TROPHY_MATCH_ATTEMPTED_AT, "le.trophy_match_attempted_at"),
)

_LIBRARY_VIEW_SELECT_LIST = ", ".join(f"{expression} AS {name}" for name, expression in _LIBRARY_VIEW_COLUMNS)

_LIBRARY_VIEW_COLUMN_INDEX: dict[_ViewColumn, int] = {
    name: index for index, (name, _) in enumerate(_LIBRARY_VIEW_COLUMNS)
}

MANUAL_ROWS_ONLY: Final = "library_entries.source = 'manual'"
OTHER_PLATFORMS_ONLY: Final = "NOT (platform = ANY(%s::text[]))"
CLEAR_OTHER_PLATFORMS_SQL: Final = f"""
            DELETE FROM library_entry_platforms
            WHERE identity_sub = %s AND game_id = %s AND {OTHER_PLATFORMS_ONLY}
            """
INSERT_PLATFORMS_SQL: Final = """
                INSERT INTO library_entry_platforms (identity_sub, game_id, platform)
                SELECT %s, %s, unnest(%s::text[])
                ON CONFLICT DO NOTHING
                """
UPSERT_MANUAL_ENTRY_SQL: Final = f"""
                INSERT INTO library_entries (identity_sub, game_id, owned_edition, is_active, source, last_seen_at)
                VALUES (%s, %s, %s, true, 'manual', now())
                ON CONFLICT (identity_sub, game_id) DO UPDATE SET
                    owned_edition = EXCLUDED.owned_edition,
                    last_seen_at = now()
                WHERE {MANUAL_ROWS_ONLY}
                """
DELETE_MANUAL_ENTRY_SQL: Final = (
    "DELETE FROM library_entries WHERE identity_sub = %s AND game_id = %s AND " + MANUAL_ROWS_ONLY
)
CLEAR_TROPHY_PROGRESS_SQL: Final = """
                UPDATE library_entries
                SET trophy_percent_completed = NULL, trophy_progress_fetched_at = NULL
                WHERE identity_sub = %s AND trophy_percent_completed IS NOT NULL
                """
HAS_TROPHY_PROGRESS_SQL: Final = (
    "SELECT EXISTS (SELECT 1 FROM library_entries WHERE identity_sub = %s AND trophy_progress_fetched_at IS NOT NULL)"
)
HOLDS_ENTRY_SQL: Final = "SELECT 1 FROM library_entries WHERE identity_sub = %s AND game_id = %s"
HIDE_ENTRY_SQL: Final = """
                INSERT INTO library_exclusions (identity_sub, game_id, reason, excluded_by)
                VALUES (%s, %s, %s, %s)
                ON CONFLICT (identity_sub, game_id) DO NOTHING
                """
UNHIDE_ENTRY_SQL: Final = "DELETE FROM library_exclusions WHERE identity_sub = %s AND game_id = %s"
COUNT_HIDDEN_SQL: Final = """
                SELECT count(*) FROM library_exclusions lx
                JOIN library_entries le ON le.identity_sub = lx.identity_sub AND le.game_id = lx.game_id
                WHERE lx.identity_sub = %s
                """
COUNT_ENTRIES_SQL: Final = "SELECT count(*) FROM library_entries WHERE identity_sub = %s"
OWNER_CONDITION: Final = "le.identity_sub = %s"
_ENTRIES_FROM: Final = """
            FROM library_entries le
            JOIN games g ON g.game_id = le.game_id
            LEFT JOIN game_enrichment ge ON ge.game_id = le.game_id
            LEFT JOIN genres gen ON gen.genre_id = ge.genre_id
            WHERE {where_clause}
        """
COUNT_MATCHING_ENTRIES_SQL: Final = "SELECT COUNT(*) " + _ENTRIES_FROM
ENTRY_ORDER: Final = "ORDER BY {sort_column} {direction}" + UNRESOLVED_LAST + ", g.canonical_title ASC"
LIST_ENTRIES_SQL: Final = f"""
                SELECT {_LIBRARY_VIEW_SELECT_LIST}
                {_ENTRIES_FROM}
                {ENTRY_ORDER}
                {PAGE_WINDOW}
                """
LIST_GENRES_SQL: Final = """
                SELECT DISTINCT gen.name
                FROM library_entries le
                JOIN game_enrichment ge ON ge.game_id = le.game_id
                JOIN genres gen ON gen.genre_id = ge.genre_id
                WHERE le.identity_sub = %s AND gen.name IS NOT NULL
                ORDER BY gen.name
                """


@dataclass(frozen=True, slots=True)
class LibraryGameView:
    game_id: str
    title: str
    genre: str | None
    rawg_rating: float | None
    opencritic_rating: float | None
    psn_rating: float | None
    psn_product_id: str | None
    rawg_enriched: bool
    opencritic_enriched: bool
    psn_enriched: bool
    is_active: bool = True
    np_communication_id: str | None = None
    percent_completed: int | None = None
    source: str = LIBRARY_SOURCE_PSN
    cover_image_url: str | None = None
    platforms: tuple[str, ...] = ()
    trophy_match: TrophyMatch = TrophyMatch.NOT_ATTEMPTED


def trophy_match_state(np_communication_id: str | None, attempted_at: object | None) -> TrophyMatch:
    if np_communication_id:
        return TrophyMatch.MATCHED
    return TrophyMatch.UNMATCHED if attempted_at is not None else TrophyMatch.NOT_ATTEMPTED


def _game_view(row: Sequence[Any]) -> LibraryGameView:
    at = _LIBRARY_VIEW_COLUMN_INDEX
    np_communication_id = row[at[_ViewColumn.NP_COMMUNICATION_ID]]
    return LibraryGameView(
        game_id=str(row[at[_ViewColumn.GAME_ID]]),
        title=row[at[_ViewColumn.TITLE]],
        genre=row[at[_ViewColumn.GENRE]],
        rawg_rating=row[at[_ViewColumn.RAWG_RATING]],
        opencritic_rating=row[at[_ViewColumn.OPENCRITIC_RATING]],
        psn_rating=row[at[_ViewColumn.PSN_RATING]],
        psn_product_id=row[at[_ViewColumn.PSN_PRODUCT_ID]],
        rawg_enriched=row[at[_ViewColumn.RAWG_ENRICHED]],
        opencritic_enriched=row[at[_ViewColumn.OPENCRITIC_ENRICHED]],
        psn_enriched=row[at[_ViewColumn.PSN_ENRICHED]],
        is_active=bool(row[at[_ViewColumn.IS_ACTIVE]]),
        np_communication_id=np_communication_id,
        percent_completed=row[at[_ViewColumn.PERCENT_COMPLETED]],
        source=row[at[_ViewColumn.SOURCE]],
        cover_image_url=row[at[_ViewColumn.COVER_IMAGE_URL]],
        platforms=tuple(row[at[_ViewColumn.PLATFORMS]] or ()),
        trophy_match=trophy_match_state(np_communication_id, row[at[_ViewColumn.TROPHY_MATCH_ATTEMPTED_AT]]),
    )


class LibraryRepository:
    def __init__(self, pool: AsyncConnectionPool) -> None:
        self._pool = pool

    @staticmethod
    async def _sync_entry_platforms(
        cur: AsyncCursor[Any],
        identity_sub: str,
        game_id: str,
        platforms: Sequence[ConsolePlatform],
    ) -> None:
        owned_platforms: list[ConsolePlatform] = []
        for platform in platforms:
            if platform not in owned_platforms:
                owned_platforms.append(platform)
        await cur.execute(CLEAR_OTHER_PLATFORMS_SQL, (identity_sub, game_id, owned_platforms))
        if owned_platforms:
            await cur.execute(INSERT_PLATFORMS_SQL, (identity_sub, game_id, owned_platforms))

    async def upsert_manual_entry(
        self, identity_sub: str, game_id: str, *, platforms: Sequence[ConsolePlatform], owned_edition: str | None
    ) -> bool:
        async with self._pool.connection() as conn, conn.cursor() as cur:
            await cur.execute(UPSERT_MANUAL_ENTRY_SQL, (identity_sub, game_id, owned_edition))
            if not cur.rowcount:
                return False
            await self._sync_entry_platforms(cur, identity_sub, game_id, platforms)
            return True

    async def delete_manual_entry(self, identity_sub: str, game_id: str) -> bool:
        async with self._pool.connection() as conn, conn.cursor() as cur:
            await cur.execute(DELETE_MANUAL_ENTRY_SQL, (identity_sub, game_id))
            return bool(cur.rowcount)

    async def clear_trophy_progress(self, identity_sub: str) -> int:
        async with self._pool.connection() as conn, conn.cursor() as cur:
            await cur.execute(CLEAR_TROPHY_PROGRESS_SQL, (identity_sub,))
            return cur.rowcount

    async def has_trophy_progress(self, identity_sub: str) -> bool:
        async with self._pool.connection() as conn, conn.cursor() as cur:
            await cur.execute(HAS_TROPHY_PROGRESS_SQL, (identity_sub,))
            row = await cur.fetchone()
        return bool(row[0]) if row is not None else False

    async def hide_entry(self, identity_sub: str, game_id: str) -> bool:
        async with self._pool.connection() as conn, conn.cursor() as cur:
            await cur.execute(HOLDS_ENTRY_SQL, (identity_sub, game_id))
            if await cur.fetchone() is None:
                return False
            await cur.execute(HIDE_ENTRY_SQL, (identity_sub, game_id, HIDDEN_REASON, identity_sub))
            return True

    async def unhide_entry(self, identity_sub: str, game_id: str) -> None:
        async with self._pool.connection() as conn, conn.cursor() as cur:
            await cur.execute(UNHIDE_ENTRY_SQL, (identity_sub, game_id))

    async def count_hidden(self, identity_sub: str) -> int:
        async with self._pool.connection() as conn, conn.cursor() as cur:
            await cur.execute(COUNT_HIDDEN_SQL, (identity_sub,))
            row = await cur.fetchone()
        return int(row[0]) if row is not None else 0

    async def count_entries(self, identity_sub: str) -> int:
        async with self._pool.connection() as conn, conn.cursor() as cur:
            await cur.execute(COUNT_ENTRIES_SQL, (identity_sub,))
            row = await cur.fetchone()
        return int(row[0]) if row is not None else 0

    async def list_entries_with_enrichment(
        self,
        identity_sub: str,
        *,
        search: str | None = None,
        genre: str | None = None,
        sort: LibrarySortField = LibrarySortField.TITLE,
        sort_dir: SortDirection = SortDirection.ASC,
        limit: int = DEFAULT_PAGE_LIMIT,
        offset: int = NO_OFFSET,
        hidden: HiddenFilter = HiddenFilter.EXCLUDE,
    ) -> tuple[list[LibraryGameView], int]:
        conditions: list[str] = [OWNER_CONDITION, HIDDEN_CONDITIONS[hidden]]
        params: list[Any] = [identity_sub]
        if search:
            conditions.append(TITLE_SEARCH_CONDITION)
            params.append(SEARCH_PATTERN.format(search))
        if genre:
            conditions.append(GENRE_CONDITION)
            params.append(genre)
        where_clause = CONDITION_SEPARATOR.join(conditions)
        page_sql = LIST_ENTRIES_SQL.format(
            where_clause=where_clause, sort_column=_SORT_COLUMNS[sort], direction=SQL_ORDER[sort_dir]
        )

        async with self._pool.connection() as conn, conn.cursor() as cur:
            await cur.execute(COUNT_MATCHING_ENTRIES_SQL.format(where_clause=where_clause), tuple(params))
            count_row = await cur.fetchone()
            assert count_row is not None
            total = count_row[0]

            await cur.execute(page_sql, (*params, limit, offset))
            rows = await cur.fetchall()

        return [_game_view(row) for row in rows], total

    async def list_genres(self, identity_sub: str) -> list[str]:
        async with self._pool.connection() as conn, conn.cursor() as cur:
            await cur.execute(LIST_GENRES_SQL, (identity_sub,))
            rows = await cur.fetchall()
        return [row[0] for row in rows]
