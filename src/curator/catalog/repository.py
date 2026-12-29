from __future__ import annotations

from collections.abc import Sequence
from dataclasses import dataclass
from datetime import datetime
from enum import StrEnum
from typing import Any, Final

from psycopg import AsyncCursor
from psycopg.types.json import Jsonb
from psycopg_pool import AsyncConnectionPool

from curator.catalog.content_kind import BROWSABLE_KIND_SQL, CONTENT_KINDS, EVERY_KIND_SQL, CatalogKind, ContentKind
from curator.catalog.cover_art import SQUARE_COVER_ART_SQL
from curator.catalog.title_normalization import edition_family, normalize_name, normalized_title
from curator.page_sql import (
    CONDITION_SEPARATOR,
    GENRE_CONDITION,
    PAGE_WINDOW,
    SEARCH_PATTERN,
    TITLE_SEARCH_CONDITION,
    UNRESOLVED_LAST,
)
from curator.psn.store_client import StorePrice, StoreProduct
from curator.query_params import NO_OFFSET, SQL_ORDER, SortDirection
from curator.scoring.size_estimation_service import SizeEstimate


class CatalogSortField(StrEnum):
    TITLE = "title"
    PRICE = "price"


DEFAULT_PAGE_LIMIT: Final = 50
DEFAULT_COLLECTIONS_LIMIT: Final = 20

UNKNOWN_KIND_MESSAGE: Final = "Unknown content kind {!r}."
NAMELESS_STORE_TITLE_MESSAGE: Final = "A store title must carry a name."

GAME_UPSERT_ADVISORY_LOCK_CLASS: Final = 1

GENRE_VOCABULARY_SQL: Final = "SELECT name FROM genres ORDER BY priority"

_CATALOG_SORT_COLUMNS: dict[CatalogSortField, str] = {
    CatalogSortField.TITLE: "g.canonical_title",
    CatalogSortField.PRICE: "price.price_discounted_cents",
}

KIND_CONDITION: Final = "g.content_kind = %s"
FRANCHISE_CONDITION: Final = "g.franchise = %s"
TIER_CONDITION: Final = "ge.aaa_tier = %s"
OWNED_CONDITION: Final = (
    "EXISTS (SELECT 1 FROM library_entries le WHERE le.game_id = g.game_id AND le.identity_sub = %s)"
)
NOT_OWNED_CONDITION: Final = "NOT " + OWNED_CONDITION

LATEST_WALKED_PRICE_SQL: Final = """
            LEFT JOIN LATERAL (
                SELECT pcc.price_is_free, pcc.price_tied_to_subscription, pcc.price_base_cents,
                       pcc.price_discounted_cents, pcc.price_discount_text, pcc.price_fetched_at
                FROM psn_catalog_cache pcc
                WHERE pcc.game_id = g.game_id AND pcc.price_fetched_at IS NOT NULL
                ORDER BY pcc.price_fetched_at DESC LIMIT 1
            ) price ON true
"""
GAME_COLUMNS_SQL: Final = f"""g.game_id, g.canonical_title, g.franchise, gen.name, ge.aaa_tier,
                       {SQUARE_COVER_ART_SQL} AS cover_image_url,
                       (
                           SELECT pcc.store_product_id FROM psn_catalog_cache pcc
                           WHERE pcc.game_id = g.game_id AND pcc.store_product_id IS NOT NULL LIMIT 1
                       ) AS store_product_id,
                       ge.critical_score, ge.oc_score, ge.psn_rating, g.content_kind,
                       price.price_is_free, price.price_tied_to_subscription, price.price_base_cents,
                       price.price_discounted_cents, price.price_discount_text, price.price_fetched_at"""
_GAMES_FROM: Final = """
            FROM games g
            LEFT JOIN game_enrichment ge ON ge.game_id = g.game_id
            LEFT JOIN genres gen ON gen.genre_id = ge.genre_id
"""
_MATCHING: Final = "WHERE {where_clause}"
GAME_ORDER: Final = "ORDER BY {sort_column} {direction}" + UNRESOLVED_LAST + ", g.canonical_title ASC, g.game_id"
COUNT_GAMES_SQL: Final = "SELECT COUNT(*) " + _GAMES_FROM + _MATCHING
LIST_GAMES_SQL: Final = f"""
                SELECT {GAME_COLUMNS_SQL}
                {_GAMES_FROM}
                {LATEST_WALKED_PRICE_SQL}
                {_MATCHING}
                {GAME_ORDER}
                {PAGE_WINDOW}
                """
GET_GAME_SQL: Final = f"""
                SELECT {GAME_COLUMNS_SQL},
                       (
                           SELECT le.trophy_percent_completed FROM library_entries le
                           WHERE le.game_id = g.game_id AND le.identity_sub = %s
                       ) AS percent_completed
                {_GAMES_FROM}
                {LATEST_WALKED_PRICE_SQL}
                WHERE g.game_id = %s
                """
LIST_ASSIGNED_GENRES_SQL: Final = """
                SELECT gen.name
                FROM genres gen
                JOIN game_enrichment ge ON ge.genre_id = gen.genre_id
                WHERE gen.active = true
                GROUP BY gen.name, gen.priority
                ORDER BY gen.priority
                """
GAME_EXISTS_SQL: Final = "SELECT 1 FROM games WHERE game_id = %s"
TITLE_ID_FOR_GAME_SQL: Final = (
    "SELECT title_id FROM psn_catalog_cache WHERE game_id = %s ORDER BY fetched_at DESC LIMIT 1"
)
SIZE_ESTIMATES_SQL: Final = (
    "SELECT estimate_id, title_pattern, aaa_tier, genre_class, platform, size_gb FROM size_estimates"
)

PUBLIC_COLLECTIONS_CONTAINING_SQL: Final = """
SELECT cd.definition_id, cd.name, cd.share_slug,
       (SELECT count(*) FROM collection_definition_items items WHERE items.definition_id = cd.definition_id),
       cd.updated_at
FROM collection_definitions cd
JOIN collection_definition_items cdi ON cdi.definition_id = cd.definition_id
WHERE cdi.game_id = %s AND cd.visibility = 'public' AND cd.share_slug IS NOT NULL
ORDER BY cd.updated_at DESC, cd.definition_id
LIMIT %s
"""
PUBLIC_COLLECTIONS_CONTAINING_COUNT_SQL: Final = """
SELECT count(*)
FROM collection_definitions cd
JOIN collection_definition_items cdi ON cdi.definition_id = cd.definition_id
WHERE cdi.game_id = %s AND cd.visibility = 'public' AND cd.share_slug IS NOT NULL
"""

ONLY_GAME_OF_CONCEPT_SQL: Final = """(
               SELECT min(gc.game_id::text)::uuid FROM game_concepts gc
               WHERE gc.concept_id = candidate.store_id
               HAVING count(*) = 1
           )"""
GAME_LINKED_TO_PRODUCT_SQL: Final = """(
               SELECT gc.game_id FROM game_concepts gc
               WHERE gc.product_id = candidate.store_id
               ORDER BY gc.concept_id LIMIT 1
           )"""
GAME_CACHED_UNDER_PRODUCT_SQL: Final = """(
               SELECT pcc.game_id FROM psn_catalog_cache pcc
               WHERE pcc.store_product_id = candidate.store_id AND pcc.game_id IS NOT NULL
               ORDER BY pcc.title_id LIMIT 1
           )"""
RESOLVE_STORE_IDS_SQL: Final = f"""
SELECT candidate.store_id,
       COALESCE({ONLY_GAME_OF_CONCEPT_SQL}, {GAME_LINKED_TO_PRODUCT_SQL}, {GAME_CACHED_UNDER_PRODUCT_SQL}) AS game_id
FROM unnest(%s::text[]) AS candidate(store_id)
"""
LOCK_TITLE_SQL: Final = "SELECT pg_advisory_xact_lock(%s, hashtext(%s))"
FIND_GAME_BY_CONCEPT_AND_TITLE_SQL: Final = """
SELECT gc.game_id FROM game_concepts gc
JOIN games g ON g.game_id = gc.game_id
WHERE gc.concept_id = %s AND g.normalized_title = %s
"""
SIBLINGS_UNDER_CONCEPT_SQL: Final = """
SELECT gc.game_id, g.normalized_title FROM game_concepts gc
JOIN games g ON g.game_id = gc.game_id
WHERE gc.concept_id = %s
"""
EDITION_KEYWORDS_SQL: Final = "SELECT keyword FROM edition_ranks ORDER BY rank, keyword"
FIND_GAME_BY_TITLE_SQL: Final = "SELECT game_id FROM games WHERE normalized_title = %s"
INSERT_WALKED_GAME_SQL: Final = """
INSERT INTO games (canonical_title, normalized_title, content_kind, store_cover_image_url)
VALUES (%s, %s, %s, %s)
RETURNING game_id
"""
INSERT_ADMITTED_GAME_SQL: Final = """
INSERT INTO games (canonical_title, normalized_title, store_cover_image_url)
VALUES (%s, %s, %s)
RETURNING game_id
"""
LINK_STORE_CONCEPT_SQL: Final = """
INSERT INTO game_concepts (concept_id, game_id, product_id)
VALUES (%s, %s, %s)
ON CONFLICT DO NOTHING
"""
FILL_STORE_COVER_SQL: Final = (
    "UPDATE games SET store_cover_image_url = %s WHERE game_id = %s AND store_cover_image_url IS NULL"
)
OPEN_ENRICHMENT_SQL: Final = "INSERT INTO game_enrichment (game_id) VALUES (%s) ON CONFLICT (game_id) DO NOTHING"

KEEP_STORED_PAYLOAD: Final = (
    "raw = CASE WHEN EXCLUDED.raw = '{}'::jsonb THEN psn_catalog_cache.raw ELSE EXCLUDED.raw END"
)
KEEP_STORED_PRICE_TIME: Final = (
    "price_fetched_at = COALESCE(EXCLUDED.price_fetched_at, psn_catalog_cache.price_fetched_at)"
)
CACHE_STORE_PRODUCT_SQL: Final = f"""
        INSERT INTO psn_catalog_cache
            (title_id, game_id, store_product_id, cover_image_url, raw, fetched_at,
             price_is_free, price_tied_to_subscription, price_base_cents,
             price_discounted_cents, price_discount_text, price_fetched_at)
        VALUES (%s, %s, %s, %s, %s, now(), %s, %s, %s, %s, %s,
                CASE WHEN %s THEN now() END)
        ON CONFLICT (title_id) DO UPDATE SET
            game_id = EXCLUDED.game_id,
            store_product_id = EXCLUDED.store_product_id,
            cover_image_url = COALESCE(EXCLUDED.cover_image_url, psn_catalog_cache.cover_image_url),
            {KEEP_STORED_PAYLOAD},
            fetched_at = now(),
            price_is_free = COALESCE(EXCLUDED.price_is_free, psn_catalog_cache.price_is_free),
            price_tied_to_subscription = COALESCE(
                EXCLUDED.price_tied_to_subscription, psn_catalog_cache.price_tied_to_subscription
            ),
            price_base_cents = CASE WHEN EXCLUDED.price_fetched_at IS NOT NULL
                THEN EXCLUDED.price_base_cents ELSE psn_catalog_cache.price_base_cents END,
            price_discounted_cents = CASE WHEN EXCLUDED.price_fetched_at IS NOT NULL
                THEN EXCLUDED.price_discounted_cents ELSE psn_catalog_cache.price_discounted_cents END,
            price_discount_text = CASE WHEN EXCLUDED.price_fetched_at IS NOT NULL
                THEN EXCLUDED.price_discount_text ELSE psn_catalog_cache.price_discount_text END,
            {KEEP_STORED_PRICE_TIME}
        """


@dataclass(frozen=True, slots=True)
class CatalogPrice:
    is_free: bool | None
    tied_to_subscription: bool | None
    base_cents: int | None
    discounted_cents: int | None
    discount_text: str | None
    fetched_at: datetime


@dataclass(frozen=True, slots=True)
class GameSummary:
    game_id: str
    canonical_title: str
    franchise: str | None
    genre: str | None
    aaa_tier: str | None
    cover_image_url: str | None = None
    store_product_id: str | None = None
    critical_score: float | None = None
    oc_score: float | None = None
    psn_rating: float | None = None
    percent_completed: int | None = None
    content_kind: ContentKind | None = None
    price: CatalogPrice | None = None


@dataclass(frozen=True, slots=True)
class CatalogPage:
    games: list[GameSummary]
    total: int
    excluded_owned: int = 0


@dataclass(frozen=True, slots=True)
class PublicCollectionSummary:
    definition_id: str
    name: str
    share_slug: str
    item_count: int
    updated_at: datetime


type PriceParameters = tuple[bool | None, bool | None, int | None, int | None, str | None, bool]


def _kind_predicate(kind: str | None) -> tuple[str, list[str]]:
    if kind is None or kind == ContentKind.GAME:
        return BROWSABLE_KIND_SQL, []
    if kind == CatalogKind.ALL:
        return EVERY_KIND_SQL, []
    if kind not in CONTENT_KINDS:
        raise ValueError(UNKNOWN_KIND_MESSAGE.format(kind))
    return KIND_CONDITION, [kind]


def _to_price(
    is_free: bool | None,
    tied_to_subscription: bool | None,
    base_cents: int | None,
    discounted_cents: int | None,
    discount_text: str | None,
    fetched_at: datetime | None,
) -> CatalogPrice | None:
    if fetched_at is None:
        return None
    return CatalogPrice(
        is_free=is_free,
        tied_to_subscription=tied_to_subscription,
        base_cents=base_cents,
        discounted_cents=discounted_cents,
        discount_text=discount_text,
        fetched_at=fetched_at,
    )


def _game_summary(columns: Sequence[Any], percent_completed: int | None = None) -> GameSummary:
    (
        game_id,
        canonical_title,
        franchise,
        genre,
        aaa_tier,
        cover_image_url,
        store_product_id,
        critical_score,
        oc_score,
        psn_rating,
        content_kind,
        *price,
    ) = columns
    return GameSummary(
        game_id=str(game_id),
        canonical_title=canonical_title,
        franchise=franchise,
        genre=genre,
        aaa_tier=aaa_tier,
        cover_image_url=cover_image_url,
        store_product_id=store_product_id,
        critical_score=critical_score,
        oc_score=oc_score,
        psn_rating=psn_rating,
        percent_completed=percent_completed,
        content_kind=content_kind,
        price=_to_price(*price),
    )


def _price_parameters(price: StorePrice | None) -> PriceParameters:
    if price is None:
        return None, None, None, None, None, False
    return (
        price.is_free,
        price.tied_to_subscription,
        price.base_cents,
        price.discounted_cents,
        price.discount_text,
        True,
    )


async def _count_games(cur: AsyncCursor[Any], conditions: Sequence[str], params: Sequence[str]) -> int:
    where_clause = CONDITION_SEPARATOR.join(conditions)
    await cur.execute(COUNT_GAMES_SQL.format(where_clause=where_clause), tuple(params))
    row = await cur.fetchone()
    assert row is not None
    (total,) = row
    return int(total)


async def _admit_store_product(
    cur: AsyncCursor[Any], product: StoreProduct, canonical_title: str, key: str
) -> tuple[str, bool]:
    await cur.execute(LOCK_TITLE_SQL, (GAME_UPSERT_ADVISORY_LOCK_CLASS, key))
    await cur.execute(FIND_GAME_BY_TITLE_SQL, (key,))
    row = await cur.fetchone()
    created = row is None
    if row is None:
        await cur.execute(INSERT_WALKED_GAME_SQL, (canonical_title, key, ContentKind.GAME, product.cover_image_url))
        row = await cur.fetchone()
        assert row is not None
    (found,) = row
    game_id = str(found)

    if product.cover_image_url is not None:
        await cur.execute(FILL_STORE_COVER_SQL, (product.cover_image_url, game_id))
    await cur.execute(OPEN_ENRICHMENT_SQL, (game_id,))
    return game_id, created


async def _cache_store_product(cur: AsyncCursor[Any], product: StoreProduct, game_id: str) -> None:
    await cur.execute(
        CACHE_STORE_PRODUCT_SQL,
        (
            product.np_title_id,
            game_id,
            product.product_id,
            product.cover_image_url,
            Jsonb(dict(product.raw)),
            *_price_parameters(product.price),
        ),
    )


async def _only_edition_sibling(cur: AsyncCursor[Any], concept_id: str, key: str) -> str | None:
    await cur.execute(SIBLINGS_UNDER_CONCEPT_SQL, (concept_id,))
    siblings = await cur.fetchall()
    if not siblings:
        return None
    await cur.execute(EDITION_KEYWORDS_SQL)
    keywords = [str(keyword) for (keyword,) in await cur.fetchall()]
    family = edition_family(key, keywords)
    match [str(game_id) for game_id, title in siblings if edition_family(str(title), keywords) == family]:
        case [only]:
            return only
    return None


class CatalogRepository:
    def __init__(self, pool: AsyncConnectionPool) -> None:
        self._pool = pool

    async def list_games(
        self,
        *,
        search: str | None = None,
        franchise: str | None = None,
        genre: str | None = None,
        aaa_tier: str | None = None,
        exclude_owned_by: str | None = None,
        kind: str | None = None,
        sort: CatalogSortField = CatalogSortField.TITLE,
        sort_dir: SortDirection = SortDirection.ASC,
        limit: int = DEFAULT_PAGE_LIMIT,
        offset: int = NO_OFFSET,
    ) -> CatalogPage:
        kind_condition, params = _kind_predicate(kind)
        matching = [kind_condition]
        if search:
            matching.append(TITLE_SEARCH_CONDITION)
            params.append(SEARCH_PATTERN.format(search))
        if franchise is not None:
            matching.append(FRANCHISE_CONDITION)
            params.append(franchise)
        if genre is not None:
            matching.append(GENRE_CONDITION)
            params.append(genre)
        if aaa_tier is not None:
            matching.append(TIER_CONDITION)
            params.append(aaa_tier)
        listed = matching
        if exclude_owned_by is not None:
            listed = [*matching, NOT_OWNED_CONDITION]
            params.append(exclude_owned_by)
        page_sql = LIST_GAMES_SQL.format(
            where_clause=CONDITION_SEPARATOR.join(listed),
            sort_column=_CATALOG_SORT_COLUMNS[sort],
            direction=SQL_ORDER[sort_dir],
        )

        async with self._pool.connection() as conn, conn.cursor() as cur:
            total = await _count_games(cur, listed, params)
            await cur.execute(page_sql, (*params, limit, offset))
            games = [_game_summary(row) for row in await cur.fetchall()]
            if exclude_owned_by is None:
                return CatalogPage(games=games, total=total)
            excluded_owned = await _count_games(cur, [*matching, OWNED_CONDITION], params)
        return CatalogPage(games=games, total=total, excluded_owned=excluded_owned)

    async def get_game(self, game_id: str, identity_sub: str | None = None) -> GameSummary | None:
        async with self._pool.connection() as conn, conn.cursor() as cur:
            await cur.execute(GET_GAME_SQL, (identity_sub, game_id))
            row = await cur.fetchone()

        if row is None:
            return None
        *columns, percent_completed = row
        return _game_summary(columns, percent_completed)

    async def list_public_collections_containing(
        self, game_id: str, *, limit: int = DEFAULT_COLLECTIONS_LIMIT
    ) -> tuple[list[PublicCollectionSummary], int]:
        async with self._pool.connection() as conn, conn.cursor() as cur:
            await cur.execute(PUBLIC_COLLECTIONS_CONTAINING_SQL, (game_id, limit))
            rows = await cur.fetchall()
            await cur.execute(PUBLIC_COLLECTIONS_CONTAINING_COUNT_SQL, (game_id,))
            count_row = await cur.fetchone()
        assert count_row is not None
        (total,) = count_row
        return [
            PublicCollectionSummary(
                definition_id=str(definition_id),
                name=name,
                share_slug=str(share_slug),
                item_count=int(item_count),
                updated_at=updated_at,
            )
            for definition_id, name, share_slug, item_count, updated_at in rows
        ], int(total)

    async def list_genres(self) -> list[str]:
        async with self._pool.connection() as conn, conn.cursor() as cur:
            await cur.execute(LIST_ASSIGNED_GENRES_SQL)
            return [name for (name,) in await cur.fetchall()]

    async def list_genre_vocabulary(self) -> list[str]:
        async with self._pool.connection() as conn, conn.cursor() as cur:
            await cur.execute(GENRE_VOCABULARY_SQL)
            return [name for (name,) in await cur.fetchall()]

    async def backfill_store_products(self, products: Sequence[StoreProduct]) -> tuple[int, int]:
        games_created = 0
        covers_cached = 0
        async with self._pool.connection() as conn, conn.cursor() as cur:
            for product in products:
                canonical_title = normalize_name(product.name)
                if canonical_title is None:
                    continue

                key = normalized_title(canonical_title)
                async with conn.transaction():
                    game_id, created = await _admit_store_product(cur, product, canonical_title, key)
                games_created += int(created)

                if product.np_title_id:
                    await _cache_store_product(cur, product, game_id)
                    covers_cached += int(bool(product.cover_image_url))
        return games_created, covers_cached

    async def game_exists(self, game_id: str) -> bool:
        async with self._pool.connection() as conn, conn.cursor() as cur:
            await cur.execute(GAME_EXISTS_SQL, (game_id,))
            return await cur.fetchone() is not None

    async def game_ids_for_store_ids(self, store_ids: Sequence[str]) -> dict[str, str]:
        if not store_ids:
            return {}

        async with self._pool.connection() as conn, conn.cursor() as cur:
            await cur.execute(RESOLVE_STORE_IDS_SQL, (list(store_ids),))
            rows = await cur.fetchall()
        return {str(store_id): str(game_id) for store_id, game_id in rows if game_id is not None}

    async def link_store_concept(
        self, game_id: str, *, concept_id: str, product_id: str | None, cover_image_url: str | None
    ) -> None:
        async with self._pool.connection() as conn, conn.cursor() as cur:
            await cur.execute(LINK_STORE_CONCEPT_SQL, (concept_id, game_id, product_id))
            if cover_image_url is not None:
                await cur.execute(FILL_STORE_COVER_SQL, (cover_image_url, game_id))

    async def admit_store_game(
        self,
        *,
        concept_id: str,
        name: str,
        product_id: str | None = None,
        cover_image_url: str | None = None,
    ) -> tuple[str, bool]:
        canonical_title = normalize_name(name)
        if canonical_title is None:
            raise ValueError(NAMELESS_STORE_TITLE_MESSAGE)
        key = normalized_title(canonical_title)
        async with self._pool.connection() as conn, conn.transaction(), conn.cursor() as cur:
            await cur.execute(LOCK_TITLE_SQL, (GAME_UPSERT_ADVISORY_LOCK_CLASS, key))

            await cur.execute(FIND_GAME_BY_CONCEPT_AND_TITLE_SQL, (concept_id, key))
            row = await cur.fetchone()
            if row is not None:
                (linked,) = row
                return str(linked), False

            sibling = await _only_edition_sibling(cur, concept_id, key)
            if sibling is not None:
                return sibling, False

            await cur.execute(FIND_GAME_BY_TITLE_SQL, (key,))
            row = await cur.fetchone()
            created = row is None
            if row is None:
                await cur.execute(INSERT_ADMITTED_GAME_SQL, (canonical_title, key, cover_image_url))
                row = await cur.fetchone()
                assert row is not None
            (found,) = row
            game_id = str(found)

            if cover_image_url is not None:
                await cur.execute(FILL_STORE_COVER_SQL, (cover_image_url, game_id))

            await cur.execute(LINK_STORE_CONCEPT_SQL, (concept_id, game_id, product_id))
            await cur.execute(OPEN_ENRICHMENT_SQL, (game_id,))
        return game_id, created

    async def title_id_for_game(self, game_id: str) -> str | None:
        async with self._pool.connection() as conn, conn.cursor() as cur:
            await cur.execute(TITLE_ID_FOR_GAME_SQL, (game_id,))
            row = await cur.fetchone()
        if row is None:
            return None
        (title_id,) = row
        return str(title_id)

    async def get_size_estimates(self) -> list[SizeEstimate]:
        async with self._pool.connection() as conn, conn.cursor() as cur:
            await cur.execute(SIZE_ESTIMATES_SQL)
            rows = await cur.fetchall()
        return [
            SizeEstimate(
                estimate_id=str(estimate_id),
                title_pattern=title_pattern,
                aaa_tier=aaa_tier,
                genre_class=genre_class,
                platform=platform,
                size_gb=float(size_gb),
            )
            for estimate_id, title_pattern, aaa_tier, genre_class, platform, size_gb in rows
        ]
