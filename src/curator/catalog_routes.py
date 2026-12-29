from __future__ import annotations

from datetime import datetime
from http import HTTPStatus
from typing import Annotated, Final

from fastapi import APIRouter, Depends, HTTPException, Query, Request
from pydantic import BaseModel

from curator.catalog.content_kind import CatalogKind, ContentKind
from curator.catalog.ps_plus_repository import PsPlusTier
from curator.catalog.ps_plus_walk_service import PsPlusWalkService
from curator.catalog.repository import CatalogPrice, CatalogRepository, CatalogSortField, GameSummary
from curator.catalog.stopped_reason import BackfillStoppedReason, WalkStoppedReason
from curator.catalog.store_backfill_service import StoreBackfillService
from curator.deps import optional_bearer, require_admin
from curator.openapi_responses import (
    BAD_GATEWAY_RESPONSES,
    BEARER_ERROR_RESPONSES,
    NOT_FOUND_RESPONSES,
    UNPROCESSABLE_RESPONSES,
)
from curator.persistence.repository import Repository
from curator.psn.store_client import PRODUCT_GENRES_FACET, PS4_GAMES_CATEGORY_ID, StoreCatalogClient
from curator.query_params import (
    AAA_TIER_PARAM,
    CATEGORY_ID_PARAM,
    FRANCHISE_PARAM,
    GENRE_PARAM,
    KIND_PARAM,
    LIMIT_PARAM,
    NO_OFFSET,
    OFFSET_PARAM,
    SEARCH_PARAM,
    SORT_DIR_PARAM,
    SORT_PARAM,
    SortDirection,
)
from curator.token_validation import TokenClaims

CATALOG_TAG: Final = "catalog"
CATALOG_PATH: Final = "/catalog"
GAMES_PATH: Final = CATALOG_PATH + "/games"
GAME_PATH: Final = GAMES_PATH + "/{game_id}"
GAME_COLLECTIONS_PATH: Final = GAME_PATH + "/collections"
GENRES_PATH: Final = CATALOG_PATH + "/genres"
GENRE_DRIFT_PATH: Final = GENRES_PATH + "/drift"
BACKFILL_PATH: Final = CATALOG_PATH + "/backfill"
PS_PLUS_WALK_PATH: Final = CATALOG_PATH + "/ps-plus/walk"

router = APIRouter(tags=[CATALOG_TAG])

PUBLIC_COLLECTIONS_LIMIT: Final = 20

EXCLUDE_OWNED_PARAM: Final = "excludeOwned"

DEFAULT_GAMES_LIMIT: Final = 50

MAX_GAMES_LIMIT: Final = 200

DEFAULT_BACKFILL_PAGES_PER_CATEGORY: Final = 20

STORE_CATALOG_CLIENT_STATE: Final = "store_catalog_client"
STORE_BACKFILL_SERVICE_STATE: Final = "store_backfill_service"
PS_PLUS_WALK_SERVICE_STATE: Final = "ps_plus_walk_service"

JSON_DUMP_MODE: Final = "json"

ALL_CATEGORIES_EMPTY_MESSAGE: Final = (
    "Every requested category returned an empty grid. The storefront answered, so these "
    "are most likely not storefront category ids. A 2xx here would be indistinguishable "
    "from having backfilled every category."
)
NO_SUCH_GAME_DETAIL: Final = "No such game."
STORE_CATALOG_CLIENT_MISSING_DETAIL: Final = "PlayStation Store catalog client is not configured."
STORE_BACKFILL_SERVICE_MISSING_DETAIL: Final = "PlayStation Store backfill service is not configured."
PS_PLUS_WALK_SERVICE_MISSING_DETAIL: Final = "PS Plus catalog walk is not configured."
NO_FACET_DETAIL: Final = (
    "Category {category_id} publishes no '{facet}' facet, so it cannot answer this question. An empty delta "
    "here would read as 'no drift' when nothing was compared."
)


def no_facet_detail(category_id: str) -> str:
    return NO_FACET_DETAIL.format(category_id=category_id, facet=PRODUCT_GENRES_FACET)


class CatalogPriceResponse(BaseModel):
    is_free: bool | None
    tied_to_subscription: bool | None
    base_cents: int | None
    discounted_cents: int | None
    discount_text: str | None
    fetched_at: datetime


class GameSummaryResponse(BaseModel):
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
    price: CatalogPriceResponse | None = None


class PublicCollectionSummaryResponse(BaseModel):
    definition_id: str
    name: str
    share_slug: str
    item_count: int
    updated_at: datetime


class GameCollectionsResponse(BaseModel):
    collections: list[PublicCollectionSummaryResponse]
    total: int


def to_game_summary_response(game: GameSummary) -> GameSummaryResponse:
    return GameSummaryResponse(
        game_id=game.game_id,
        canonical_title=game.canonical_title,
        franchise=game.franchise,
        genre=game.genre,
        aaa_tier=game.aaa_tier,
        cover_image_url=game.cover_image_url,
        store_product_id=game.store_product_id,
        critical_score=game.critical_score,
        oc_score=game.oc_score,
        psn_rating=game.psn_rating,
        percent_completed=game.percent_completed,
        content_kind=game.content_kind,
        price=_price_response(game.price),
    )


def _price_response(price: CatalogPrice | None) -> CatalogPriceResponse | None:
    if price is None:
        return None
    return CatalogPriceResponse(
        is_free=price.is_free,
        tied_to_subscription=price.tied_to_subscription,
        base_cents=price.base_cents,
        discounted_cents=price.discounted_cents,
        discount_text=price.discount_text,
        fetched_at=price.fetched_at,
    )


class CatalogGamesResponse(BaseModel):
    games: list[GameSummaryResponse]
    total: int = 0
    excluded_owned: int = 0


class CatalogGenresResponse(BaseModel):
    genres: list[str] = []


class CatalogGenreDriftResponse(BaseModel):
    category_id: str
    missing_from_table: list[str] = []
    missing_from_facet: list[str] = []
    matched: int = 0


class CategoryBackfillResult(BaseModel):
    category_id: str
    next_offset: int
    completed: bool
    pages_read: int
    products_seen: int
    games_created: int
    covers_cached: int
    stopped_reason: BackfillStoppedReason | None


class BackfillRejectedDetail(BaseModel):
    message: str
    categories: list[CategoryBackfillResult]


class CatalogBackfillResponse(BaseModel):
    completed: bool
    games_created: int
    covers_cached: int
    categories: list[CategoryBackfillResult]


class CatalogBackfillRequest(BaseModel):
    category_ids: list[str]
    max_pages_per_category: int | None = DEFAULT_BACKFILL_PAGES_PER_CATEGORY
    start_offsets: dict[str, int] = {}


class PsPlusWalkRequest(BaseModel):
    max_pages_per_category: int | None = None


class PsPlusCategoryWalkResult(BaseModel):
    category_id: str
    tier: PsPlusTier
    walk_id: str
    pages_read: int
    distinct_products: int
    reported_total: int | None
    coverage_shortfall: int
    stopped_reason: WalkStoppedReason | None
    completed: bool


class PsPlusWalkResponse(BaseModel):
    categories: list[PsPlusCategoryWalkResult]


@router.get(GAMES_PATH, responses=BEARER_ERROR_RESPONSES)
async def list_games(
    request: Request,
    claims: Annotated[TokenClaims | None, Depends(optional_bearer)],
    search: Annotated[str | None, Query(alias=SEARCH_PARAM)] = None,
    franchise: Annotated[str | None, Query(alias=FRANCHISE_PARAM)] = None,
    genre: Annotated[str | None, Query(alias=GENRE_PARAM)] = None,
    aaa_tier: Annotated[str | None, Query(alias=AAA_TIER_PARAM)] = None,
    exclude_owned: Annotated[bool, Query(alias=EXCLUDE_OWNED_PARAM)] = False,
    kind: Annotated[CatalogKind, Query(alias=KIND_PARAM)] = CatalogKind.GAME,
    sort: Annotated[CatalogSortField, Query(alias=SORT_PARAM)] = CatalogSortField.TITLE,
    sort_dir: Annotated[SortDirection, Query(alias=SORT_DIR_PARAM)] = SortDirection.ASC,
    limit: Annotated[int, Query(ge=1, le=MAX_GAMES_LIMIT, alias=LIMIT_PARAM)] = DEFAULT_GAMES_LIMIT,
    offset: Annotated[int, Query(ge=NO_OFFSET, alias=OFFSET_PARAM)] = NO_OFFSET,
) -> CatalogGamesResponse:
    """Browse the shared game catalog, optionally filtered by title, franchise, genre, or publisher tier.

    Anonymous, as the catalog is public. A signed-in caller may additionally ask for
    ``excludeOwned=true``, which drops the games they already hold a library entry for -- what backs
    Librarian's "add a game by hand" search, where offering a title the owner already has is noise and
    adding it does nothing. The exclusion is a SQL predicate, so ``total`` and the paging stay honest;
    filtering a returned page client-side would hide the addable games sitting behind the owned ones.
    The parameter is ignored for an anonymous caller rather than rejected, because there is no library to
    subtract and the route's public contract does not change.

    :param q: Optional case-insensitive title substring filter.
    :param exclude_owned: Drop the caller's own library entries; honoured only when a bearer token
        identifies them.
    :param kind: Which content kinds to browse. The default, ``game``, excludes only entries proven to be
        something else (an unclassified entry browses as a game); ``all`` lifts the exclusion; any other
        kind lists exactly that kind.
    :param sort: ``title`` or ``price``. Games with no recorded price sort last under ``price`` in either
        direction.
    :param sort_dir: Sort direction.
    :returns: A page of matching games, plus the total matching count.
    """
    repository: CatalogRepository = request.app.state.catalog_repository
    page = await repository.list_games(
        search=search,
        franchise=franchise,
        genre=genre,
        aaa_tier=aaa_tier,
        exclude_owned_by=claims.sub if exclude_owned and claims else None,
        kind=kind,
        sort=sort,
        sort_dir=sort_dir,
        limit=limit,
        offset=offset,
    )
    games: list[GameSummary] = page.games
    return CatalogGamesResponse(
        excluded_owned=page.excluded_owned,
        games=[to_game_summary_response(game) for game in games],
        total=page.total,
    )


@router.get(GAME_PATH, responses=NOT_FOUND_RESPONSES)
async def get_game(
    request: Request, game_id: str, claims: Annotated[TokenClaims | None, Depends(optional_bearer)]
) -> GameSummaryResponse:
    """Read one catalogued game, including the caller's own trophy progress when they are signed in and
    harvesting trophies.

    :raises fastapi.HTTPException: 404, if no game has that id.
    """
    repository: CatalogRepository = request.app.state.catalog_repository
    game = await repository.get_game(game_id, await _trophy_harvesting_sub(request, claims))
    if game is None:
        raise HTTPException(status_code=HTTPStatus.NOT_FOUND, detail=NO_SUCH_GAME_DETAIL)

    return to_game_summary_response(game)


async def _trophy_harvesting_sub(request: Request, claims: TokenClaims | None) -> str | None:
    if claims is None:
        return None
    repository: Repository = request.app.state.repository
    link = await repository.get_link(claims.sub)
    return claims.sub if link is not None and link.harvest_trophies else None


@router.get(GAME_COLLECTIONS_PATH)
async def get_game_collections(request: Request, game_id: str) -> GameCollectionsResponse:
    """List the public collections that contain a game, newest first. Anonymous, and never varies by
    viewer: the answer lands on an indexed page.

    Only ``public`` collections are listed. An ``unlisted`` collection stays reachable by its share link
    and is deliberately absent here.

    :returns: Up to twenty collections and the total count of public ones containing the game.
    """
    repository: CatalogRepository = request.app.state.catalog_repository
    collections, total = await repository.list_public_collections_containing(game_id, limit=PUBLIC_COLLECTIONS_LIMIT)
    return GameCollectionsResponse(
        collections=[
            PublicCollectionSummaryResponse(
                definition_id=collection.definition_id,
                name=collection.name,
                share_slug=collection.share_slug,
                item_count=collection.item_count,
                updated_at=collection.updated_at,
            )
            for collection in collections
        ],
        total=total,
    )


@router.get(GENRES_PATH)
async def list_genres(request: Request) -> CatalogGenresResponse:
    """List the genres ``GET /catalog/games`` can actually be filtered by.

    :returns: Every genre assigned to at least one game, ordered by curation priority.
    """
    repository: CatalogRepository = request.app.state.catalog_repository
    return CatalogGenresResponse(genres=await repository.list_genres())


@router.get(GENRE_DRIFT_PATH, responses=BAD_GATEWAY_RESPONSES)
async def genre_vocabulary_drift(
    request: Request,
    _claims: Annotated[TokenClaims, Depends(require_admin)],
    category_id: Annotated[str, Query(alias=CATEGORY_ID_PARAM)] = PS4_GAMES_CATEGORY_ID,
) -> CatalogGenreDriftResponse:
    """Report where the ``genres`` reference table and the storefront's live ``productGenres`` facet
    disagree. Admin-scoped.

    **This endpoint writes nothing.** It never inserts, updates or deletes a genre, and it never
    auto-syncs one. Migration ``0036`` seeds the vocabulary from a migration precisely so a rebuilt
    database is byte-identical and independent of PSN being reachable; a reported delta is material for a
    human to turn into the next migration, and applying it here would reintroduce exactly the
    nondeterminism ``0036`` removed. That is a contract, not an implementation detail.

    Comparison is on ``genres.name`` only. ``display_name`` and ``priority`` are Curator's own editorial
    judgment and are deliberately not sourced from PSN, so a difference in either is not facet drift and
    is not reported as one.

    :param category_id: Which storefront category to read the facet from. Must be one that publishes
        ``productGenres``; a category that does not is rejected rather than reported as no drift.
    :returns: Live facet keys with no ``genres`` row, ``genres`` rows the storefront no longer publishes,
        and how many names matched.
    :raises fastapi.HTTPException: 502, if the storefront answered but published no ``productGenres``
        facet for that category. 503 if ``app.state.store_catalog_client`` is absent -- ``create_app``
        always constructs one, so no deployment reaches that arm; it is a guard against a test or a
        future factory that leaves the attribute unset, not a deployment mode.
    """
    store_client: StoreCatalogClient | None = getattr(request.app.state, STORE_CATALOG_CLIENT_STATE, None)
    if store_client is None:
        raise HTTPException(status_code=HTTPStatus.SERVICE_UNAVAILABLE, detail=STORE_CATALOG_CLIENT_MISSING_DETAIL)

    census = await store_client.facet_census(category_id, PRODUCT_GENRES_FACET)
    if census is None:
        raise HTTPException(status_code=HTTPStatus.BAD_GATEWAY, detail=no_facet_detail(category_id))

    repository: CatalogRepository = request.app.state.catalog_repository
    stored = set(await repository.list_genre_vocabulary())
    live = set(census)
    return CatalogGenreDriftResponse(
        category_id=category_id,
        missing_from_table=sorted(live - stored),
        missing_from_facet=sorted(stored - live),
        matched=len(live & stored),
    )


@router.post(BACKFILL_PATH, responses=UNPROCESSABLE_RESPONSES)
async def backfill_catalog(
    request: Request, body: CatalogBackfillRequest, _claims: Annotated[TokenClaims, Depends(require_admin)]
) -> CatalogBackfillResponse:
    """Seed the shared catalog by walking public PlayStation Store categories. Admin-scoped.

    Bounded by ``max_pages_per_category``; each category reports a ``next_offset`` to resume from.

    :returns: Per-category progress plus run totals.
    :raises fastapi.HTTPException: 422, if every requested category yielded no products at all --
        the storefront answers 200 with an empty grid for an id that is not a category, and a 2xx
        would report that as a completed backfill. Its ``detail`` carries the same per-category rows a
        2xx would, so the caller can still see pages read and ``stopped_reason`` per id rather than
        being told only that the whole request failed. 503, if ``app.state.store_backfill_service`` is
        absent -- ``create_app`` always constructs one, so no deployment reaches that arm.
    """
    backfill_service: StoreBackfillService | None = getattr(request.app.state, STORE_BACKFILL_SERVICE_STATE, None)
    if backfill_service is None:
        raise HTTPException(status_code=HTTPStatus.SERVICE_UNAVAILABLE, detail=STORE_BACKFILL_SERVICE_MISSING_DETAIL)

    summary = await backfill_service.backfill(
        body.category_ids,
        max_pages_per_category=body.max_pages_per_category,
        start_offsets=body.start_offsets,
    )
    categories = [
        CategoryBackfillResult(
            category_id=progress.category_id,
            next_offset=progress.next_offset,
            completed=progress.completed,
            pages_read=progress.pages_read,
            products_seen=progress.products_seen,
            games_created=progress.games_created,
            covers_cached=progress.covers_cached,
            stopped_reason=progress.stopped_reason,
        )
        for progress in summary.categories
    ]
    if categories and all(result.stopped_reason == WalkStoppedReason.NO_PRODUCTS for result in categories):
        raise HTTPException(
            status_code=HTTPStatus.UNPROCESSABLE_ENTITY,
            detail=BackfillRejectedDetail(message=ALL_CATEGORIES_EMPTY_MESSAGE, categories=categories).model_dump(
                mode=JSON_DUMP_MODE
            ),
        )

    return CatalogBackfillResponse(
        completed=summary.completed,
        games_created=summary.games_created,
        covers_cached=summary.covers_cached,
        categories=categories,
    )


@router.post(PS_PLUS_WALK_PATH, responses=BEARER_ERROR_RESPONSES)
async def walk_ps_plus_catalog(
    request: Request, body: PsPlusWalkRequest, _claims: Annotated[TokenClaims, Depends(require_admin)]
) -> PsPlusWalkResponse:
    """Walk the PS Plus catalog categories into their membership table. Admin-scoped.

    Each category walks under its own advisory lock; a category whose storefront ``reportingName`` no
    longer starts with the stored prefix stops as ``category_renamed`` and records nothing.

    :returns: Per-category progress, including the coverage shortfall that decides whether departures
        were marked.
    :raises fastapi.HTTPException: 503, if ``app.state.ps_plus_walk_service`` is absent, which no
        deployment reaches because ``create_app`` always constructs one.
    """
    walk_service: PsPlusWalkService | None = getattr(request.app.state, PS_PLUS_WALK_SERVICE_STATE, None)
    if walk_service is None:
        raise HTTPException(status_code=HTTPStatus.SERVICE_UNAVAILABLE, detail=PS_PLUS_WALK_SERVICE_MISSING_DETAIL)

    results = await walk_service.walk_all(max_pages_per_category=body.max_pages_per_category)
    return PsPlusWalkResponse(
        categories=[
            PsPlusCategoryWalkResult(
                category_id=progress.category_id,
                tier=progress.tier,
                walk_id=progress.walk_id,
                pages_read=progress.pages_read,
                distinct_products=progress.distinct_products,
                reported_total=progress.reported_total,
                coverage_shortfall=progress.coverage_shortfall,
                stopped_reason=progress.stopped_reason,
                completed=progress.completed,
            )
            for progress in results
        ]
    )
