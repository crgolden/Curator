from __future__ import annotations

from datetime import UTC, datetime
from enum import StrEnum
from http import HTTPStatus
from typing import Annotated, Any, Final

from fastapi import APIRouter, Depends, HTTPException, Query, Request, Response
from pydantic import BaseModel, Field, model_validator

from curator.audit.recorded import recorded, request_recorder
from curator.audit.repository import ACTION_LIBRARY_REFRESH_REQUESTED, ACTION_STORE_SEARCH
from curator.catalog.repository import CatalogRepository
from curator.catalog_routes import GameSummaryResponse, to_game_summary_response
from curator.deps import PREFERENCE_NOT_LINKED_DETAIL, PSN_AUTH_FAILED_DETAIL, require_bearer
from curator.jobs.queue_publisher import QueuePublisher
from curator.jobs.repository import JOB_KIND_LIBRARY_REFRESH, JobRunsRepository
from curator.jobs.staleness import abandoned_run_reason
from curator.library.repository import (
    LIBRARY_SOURCE_PSN,
    HiddenFilter,
    LibraryRepository,
    LibrarySortField,
    TrophyMatch,
)
from curator.openapi_responses import (
    BAD_REQUEST_OR_NOT_FOUND_OR_CONFLICT_RESPONSES,
    BEARER_ERROR_RESPONSES,
    NOT_FOUND_RESPONSES,
)
from curator.persistence.repository import Repository
from curator.psn.errors import PsnAuthError
from curator.psn.models import GameSearchResult
from curator.psn.social_client import (
    GameSearchDomain,
    SocialClient,
    SocialClientFactory,
)
from curator.psn.title_platform import (
    ConsolePlatform,
    console_platform,
    platform_for_title_id,
    platform_vocabulary_message,
)
from curator.query_params import HIDDEN_PARAM, LIMIT_PARAM, NO_OFFSET, SEARCH_PARAM, SORT_DIR_PARAM, SortDirection
from curator.token_validation import TokenClaims

LIBRARY_TAG: Final = "library"
LIBRARY_PATH: Final = "/library"
GENRES_PATH: Final = LIBRARY_PATH + "/genres"
HIDDEN_PATH: Final = LIBRARY_PATH + "/{game_id}/hidden"
MANUAL_PATH: Final = LIBRARY_PATH + "/manual"
MANUAL_CANDIDATES_PATH: Final = MANUAL_PATH + "/candidates"
MANUAL_SEARCH_PATH: Final = MANUAL_PATH + "/search"
MANUAL_GAME_PATH: Final = MANUAL_PATH + "/{game_id}"
REFRESH_PATH: Final = LIBRARY_PATH + "/refresh"
REFRESH_RUN_PATH: Final = REFRESH_PATH + "/{run_id}"

router = APIRouter(tags=[LIBRARY_TAG])


class StoreUnavailableReason(StrEnum):
    NO_PSN_LINK = "no_psn_link"
    PSN_AUTH_FAILED = "psn_auth_failed"


class TrophyProgressState(StrEnum):
    OFF = "off"
    PENDING = "pending"
    ON = "on"


class TrophyProgressReason(StrEnum):
    NO_LINK = "no_link"
    HARVEST_OFF = "harvest_off"
    NEVER_REFRESHED = "never_refreshed"


INCLUDE_STORE_PARAM: Final = "includeStore"
SEARCH_DOMAIN_PARAM: Final = "domain"

DEFAULT_CANDIDATES_LIMIT: Final = 10
DEFAULT_STORE_SEARCH_LIMIT: Final = 20
MAX_STORE_SEARCH_LIMIT: Final = 50
DEFAULT_LIBRARY_LIMIT: Final = 20
MAX_LIBRARY_LIMIT: Final = 100

LIBRARY_REFRESH_RUN_NOUN: Final = "refresh"
AFTER_FIELD_VALIDATION: Final = "after"

ONE_GAME_REFERENCE_MESSAGE: Final = "Name the game with exactly one of 'game_id' or 'store_hit'."
UNKNOWN_GAME_DETAIL: Final = "Unknown game."
NOT_IN_THE_STORE_DETAIL: Final = "That title is not in the PlayStation Store results for this search."
ALREADY_OWNED_DETAIL: Final = "That game is already in your library from PlayStation Network."
NO_MANUAL_ENTRY_DETAIL: Final = "No manually-added entry for that game."
NOT_IN_LIBRARY_DETAIL: Final = "That game is not in your library."
REFRESH_QUEUE_MISSING_DETAIL: Final = "Library refresh queue is not configured."
REFRESH_RUN_NOT_FOUND_DETAIL: Final = "Library refresh run not found."


class LibraryGameResponse(BaseModel):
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
    is_active: bool
    percent_completed: int | None
    source: str = LIBRARY_SOURCE_PSN
    cover_image_url: str | None
    platforms: list[str] = []
    trophy_match: TrophyMatch = TrophyMatch.NOT_ATTEMPTED


class TrophyProgressResponse(BaseModel):
    state: TrophyProgressState
    reason: TrophyProgressReason | None


class LibraryPageResponse(BaseModel):
    games: list[LibraryGameResponse]
    total: int
    trophy_progress: TrophyProgressResponse
    hidden_count: int = 0


class LibraryGenresResponse(BaseModel):
    genres: list[str]


class LibraryRefreshResponse(BaseModel):
    run_id: str


class LibraryRefreshStatusResponse(BaseModel):
    run_id: str
    status: str
    error: str | None
    result_summary: dict[str, Any] | None


class ManualStoreHitRequest(BaseModel):
    query: str = Field(min_length=1)
    id: str = Field(min_length=1)


class ManualGameRequest(BaseModel):
    game_id: str | None = None
    store_hit: ManualStoreHitRequest | None = None
    platforms: list[str] = []
    native_ps5: bool = False
    ps4_eligible: bool = False
    owned_edition: str | None = None

    @model_validator(mode=AFTER_FIELD_VALIDATION)
    def _exactly_one_game_reference(self) -> ManualGameRequest:
        if (self.game_id is None) == (self.store_hit is None):
            raise ValueError(ONE_GAME_REFERENCE_MESSAGE)
        return self


def _requested_platforms(body: ManualGameRequest) -> list[ConsolePlatform]:
    resolved: list[ConsolePlatform] = []
    for value in body.platforms:
        try:
            platform = console_platform(value)
        except ValueError as exc:
            raise HTTPException(status_code=HTTPStatus.BAD_REQUEST, detail=platform_vocabulary_message()) from exc
        if platform not in resolved:
            resolved.append(platform)

    legacy_pair: tuple[tuple[ConsolePlatform, bool], ...] = (
        (ConsolePlatform.PS5, body.native_ps5),
        (ConsolePlatform.PS4, body.ps4_eligible),
    )
    for platform, requested in legacy_pair:
        if requested and platform not in resolved:
            resolved.append(platform)
    return resolved


class StoreSearchResultResponse(BaseModel):
    id: str | None
    kind: str | None
    game_id: str | None
    default_product_id: str | None
    name: str | None
    platforms: list[str] = []
    cover_image_url: str | None
    classification: str | None
    price: str | None
    discounted_price: str | None
    is_free: bool | None


class StoreSearchResponse(BaseModel):
    domain: str
    results: list[StoreSearchResultResponse]


class ManualCandidatesResponse(BaseModel):
    catalog: list[GameSummaryResponse] = []
    store: list[StoreSearchResultResponse] = []
    already_owned: int = 0
    store_consulted: bool = False
    store_unavailable: StoreUnavailableReason | None = None


@router.get(MANUAL_CANDIDATES_PATH, responses=NOT_FOUND_RESPONSES)
async def manual_add_candidates(
    request: Request,
    claims: Annotated[TokenClaims, Depends(require_bearer)],
    q: Annotated[str, Query(min_length=1, alias=SEARCH_PARAM)],
    include_store: Annotated[bool, Query(alias=INCLUDE_STORE_PARAM)] = False,
    limit: Annotated[int, Query(ge=1, le=MAX_STORE_SEARCH_LIMIT, alias=LIMIT_PARAM)] = DEFAULT_CANDIDATES_LIMIT,
) -> ManualCandidatesResponse:
    """Answer "what can I still add by hand for this name?" in one call.

    The catalog is asked first, with the caller's own library excluded, because it costs nothing. The
    Store is consulted when the catalog knew nothing about the term at all, or when the caller asks for it
    with ``includeStore`` -- which they need, because **a catalog hit is not evidence the catalog has the
    game they mean**. The catalog is a partial mirror of the Store, so a search can return real titles and
    still miss the one in the caller's hands; only the caller can say "not these".

    A term whose every catalog match was dropped as already-owned counts as answered, even though the
    remaining list is empty. Escalating there would spend a PSN search to propose a game the caller
    already holds, and :func:`add_manual_game` answers 409 for exactly that.

    A Store search spends the caller's PSN credentials, so it is never implicit on a term the catalog
    already answered, and its absence is reported rather than raised: an unlinked account is a state of
    this answer, not a failure of the request.

    :param q: The name to look for.
    :param include_store: Ask for the Store even when the catalog answered.
    :param limit: Maximum candidates per source.
    """
    catalog_repository: CatalogRepository = request.app.state.catalog_repository
    page = await catalog_repository.list_games(search=q, exclude_owned_by=claims.sub, limit=limit)
    catalog = [to_game_summary_response(game) for game in page.games]

    catalog_answered = bool(catalog) or page.excluded_owned > 0
    if catalog_answered and not include_store:
        return ManualCandidatesResponse(catalog=catalog, already_owned=page.excluded_owned)

    try:
        hits = await _search_the_store(request, claims.sub, q, domain=GameSearchDomain.FULL_GAMES, limit=limit)
    except HTTPException as exc:
        unavailable: StoreUnavailableReason = StoreUnavailableReason.PSN_AUTH_FAILED
        if exc.status_code == HTTPStatus.NOT_FOUND:
            unavailable = StoreUnavailableReason.NO_PSN_LINK
        return ManualCandidatesResponse(
            catalog=catalog, already_owned=page.excluded_owned, store_unavailable=unavailable
        )

    game_ids = await catalog_repository.game_ids_for_store_ids([hit.id for hit in hits if hit.id])
    return ManualCandidatesResponse(
        catalog=catalog,
        store=[_to_store_result(hit, game_ids) for hit in hits],
        already_owned=page.excluded_owned,
        store_consulted=True,
    )


@router.get(MANUAL_SEARCH_PATH, responses=NOT_FOUND_RESPONSES)
async def search_store_for_manual_add(
    request: Request,
    claims: Annotated[TokenClaims, Depends(require_bearer)],
    q: Annotated[str, Query(min_length=1, alias=SEARCH_PARAM)],
    domain: Annotated[GameSearchDomain, Query(alias=SEARCH_DOMAIN_PARAM)] = GameSearchDomain.FULL_GAMES,
    limit: Annotated[int, Query(ge=1, le=MAX_STORE_SEARCH_LIMIT, alias=LIMIT_PARAM)] = DEFAULT_STORE_SEARCH_LIMIT,
) -> StoreSearchResponse:
    """Search the PlayStation Store by name, so a manual add can be checked against a real store entry.

    Sits with the manual-add flow it serves rather than under ``/catalog``, whose browse routes are
    deliberately anonymous: this one spends the caller's own PSN token, because the operation lives on the
    authenticated mobile gateway and the anonymous storefront has no search at all. Requiring a PSN link
    adds no restriction -- ``POST /library/manual`` is a library operation and the library already needs
    one.

    **This route reads PSN and writes nothing.** Admitting a hit to the catalog is
    :func:`add_manual_game`'s ``store_hit`` branch, which re-runs this search server-side rather than
    trusting anything the client echoes back.

    No harvest preference gates it: it reads the public store, never the caller's own PSN data, so
    ``curator.deps.require_preference`` would gate a store lookup on a flag about harvesting a profile.

    :param q: The search term.
    :param domain: Which store domain to read -- full games (the default) or add-ons.
    :param limit: Maximum hits to return, paged out of PSN as far as it takes.
    :raises fastapi.HTTPException: 404, if the caller has no PSN link; 401, if PSN rejects the stored token.
    """
    catalog_repository: CatalogRepository = request.app.state.catalog_repository
    results = await _search_the_store(request, claims.sub, q, domain=domain, limit=limit)
    game_ids = await catalog_repository.game_ids_for_store_ids([result.id for result in results if result.id])

    return StoreSearchResponse(domain=domain, results=[_to_store_result(result, game_ids) for result in results])


def _to_store_result(result: GameSearchResult, game_ids: dict[str, str]) -> StoreSearchResultResponse:
    return StoreSearchResultResponse(
        id=result.id,
        kind=result.kind,
        game_id=game_ids.get(result.id) if result.id is not None else None,
        default_product_id=result.default_product_id,
        name=result.name,
        platforms=list(result.platforms),
        cover_image_url=result.cover_image_url,
        classification=result.classification,
        price=result.price,
        discounted_price=result.discounted_price,
        is_free=result.is_free,
    )


async def _search_the_store(
    request: Request, sub: str, query: str, *, domain: GameSearchDomain, limit: int
) -> list[GameSearchResult]:
    social_client_factory: SocialClientFactory = request.app.state.social_client_factory
    async with recorded(request_recorder(request), sub, ACTION_STORE_SEARCH, str(domain)):
        try:
            client: SocialClient = await social_client_factory(sub)
        except RuntimeError as exc:
            raise HTTPException(status_code=HTTPStatus.NOT_FOUND, detail=PREFERENCE_NOT_LINKED_DETAIL) from exc

        try:
            return await client.universal_search_games(query, domain=domain, limit=limit)
        except PsnAuthError as exc:
            raise HTTPException(status_code=HTTPStatus.UNAUTHORIZED, detail=PSN_AUTH_FAILED_DETAIL) from exc


@router.post(MANUAL_PATH, status_code=HTTPStatus.NO_CONTENT, responses=BAD_REQUEST_OR_NOT_FOUND_OR_CONFLICT_RESPONSES)
async def add_manual_game(
    request: Request, body: ManualGameRequest, claims: Annotated[TokenClaims, Depends(require_bearer)]
) -> Response:
    """Add a game the user owns that PSN's entitlement API has no record of -- a physical disc, typically.

    Idempotent for the caller's own manual entries, and it never overwrites a PSN-sourced one. A game the
    caller already holds from PSN answers **409** rather than 204: the guard has always declined to write,
    but reporting success anyway told users their game had been added when nothing had changed. A lapsed
    entitlement is exactly this shape -- the row is inactive and invisible in a filtered view, so the game
    looks absent right up until the add silently does nothing.

    A ``store_hit`` body admits the title to the shared catalog first, so a game the PlayStation Store
    plainly carries stops being unaddable merely because no user's library has ever ingested it. The
    search is re-run here with the hit's own ``query`` and matched on its ``id``, so nothing the client says
    about the game reaches the catalog. The platforms come from PSN's own ``platforms`` array unless the
    caller named some, so a PS3, Vita or PSP disc reaches the right platform with no prefix table on the
    client. A ``game_id`` body keeps deriving its platform from the catalog's stored npTitleId prefix
    (:func:`~curator.psn.title_platform.platform_for_title_id`); an unknown or non-game prefix leaves the
    entry with no platform rather than guessing at one.

    :raises fastapi.HTTPException: 400, if ``platforms`` names anything outside
        :data:`~curator.psn.title_platform.CONSOLE_PLATFORM_IDS`; 404, if ``game_id`` is not a known
        catalog game, if a ``store_hit`` matches nothing PSN returned for its own query, or if a
        ``store_hit`` caller has no PSN link; 409, if the caller already holds the game from PSN;
        401, if PSN rejects the caller's stored token.
    """
    library_repository: LibraryRepository = request.app.state.library_repository
    catalog_repository: CatalogRepository = request.app.state.catalog_repository

    if body.store_hit is not None:
        platforms = _requested_platforms(body)
        game_id, store_platforms = await _admit_store_hit(request, claims.sub, body.store_hit)
        platforms = platforms or store_platforms
    else:
        assert body.game_id is not None
        game_id = body.game_id
        if not await catalog_repository.game_exists(game_id):
            raise HTTPException(status_code=HTTPStatus.NOT_FOUND, detail=UNKNOWN_GAME_DETAIL)
        platforms = _requested_platforms(body)
        if not platforms:
            derived = platform_for_title_id(await catalog_repository.title_id_for_game(game_id))
            platforms = [derived] if derived is not None else []

    written = await library_repository.upsert_manual_entry(
        claims.sub, game_id, platforms=platforms, owned_edition=body.owned_edition
    )
    if not written:
        raise HTTPException(status_code=HTTPStatus.CONFLICT, detail=ALREADY_OWNED_DETAIL)
    return Response(status_code=HTTPStatus.NO_CONTENT)


async def _admit_store_hit(
    request: Request, sub: str, store_hit: ManualStoreHitRequest
) -> tuple[str, list[ConsolePlatform]]:
    catalog_repository: CatalogRepository = request.app.state.catalog_repository
    results = await _search_the_store(
        request, sub, store_hit.query, domain=GameSearchDomain.FULL_GAMES, limit=MAX_STORE_SEARCH_LIMIT
    )
    hit = next((result for result in results if result.id == store_hit.id), None)
    if hit is None or not hit.name or not hit.name.strip():
        raise HTTPException(status_code=HTTPStatus.NOT_FOUND, detail=NOT_IN_THE_STORE_DETAIL)

    store_ids = [store_hit.id] + ([hit.default_product_id] if hit.default_product_id else [])
    resolved = await catalog_repository.game_ids_for_store_ids(store_ids)
    already_held = next((resolved[store_id] for store_id in store_ids if store_id in resolved), None)
    if already_held is not None:
        await catalog_repository.link_store_concept(
            already_held,
            concept_id=store_hit.id,
            product_id=hit.default_product_id,
            cover_image_url=hit.cover_image_url,
        )
        game_id = already_held
    else:
        game_id, _created = await catalog_repository.admit_store_game(
            concept_id=store_hit.id,
            name=hit.name,
            product_id=hit.default_product_id,
            cover_image_url=hit.cover_image_url,
        )

    platforms: list[ConsolePlatform] = []
    for value in hit.platforms:
        try:
            platform = console_platform(value)
        except ValueError:
            continue
        if platform not in platforms:
            platforms.append(platform)
    return game_id, platforms


@router.delete(MANUAL_GAME_PATH, status_code=HTTPStatus.NO_CONTENT, responses=NOT_FOUND_RESPONSES)
async def remove_manual_game(
    request: Request, game_id: str, claims: Annotated[TokenClaims, Depends(require_bearer)]
) -> Response:
    """Remove a manually-added game. Never deletes a PSN-sourced row.

    :raises fastapi.HTTPException: 404, if the caller has no manual entry for that game.
    """
    library_repository: LibraryRepository = request.app.state.library_repository
    if not await library_repository.delete_manual_entry(claims.sub, game_id):
        raise HTTPException(status_code=HTTPStatus.NOT_FOUND, detail=NO_MANUAL_ENTRY_DETAIL)
    return Response(status_code=HTTPStatus.NO_CONTENT)


@router.get(GENRES_PATH, responses=BEARER_ERROR_RESPONSES)
async def get_library_genres(
    request: Request, claims: Annotated[TokenClaims, Depends(require_bearer)]
) -> LibraryGenresResponse:
    """Return the distinct, sorted set of genres present in the caller's own library -- backs the
    library page's genre filter dropdown."""
    library_repository: LibraryRepository = request.app.state.library_repository
    genres = await library_repository.list_genres(claims.sub)
    return LibraryGenresResponse(genres=genres)


@router.get(LIBRARY_PATH, responses=BEARER_ERROR_RESPONSES)
async def get_library(
    request: Request,
    claims: Annotated[TokenClaims, Depends(require_bearer)],
    q: Annotated[str | None, Query()] = None,
    genre: Annotated[str | None, Query()] = None,
    sort: Annotated[LibrarySortField, Query()] = LibrarySortField.TITLE,
    sort_dir: Annotated[SortDirection, Query(alias=SORT_DIR_PARAM)] = SortDirection.ASC,
    limit: Annotated[int, Query(ge=1, le=MAX_LIBRARY_LIMIT)] = DEFAULT_LIBRARY_LIMIT,
    offset: Annotated[int, Query(ge=NO_OFFSET)] = NO_OFFSET,
    hidden: Annotated[HiddenFilter, Query(alias=HIDDEN_PARAM)] = HiddenFilter.EXCLUDE,
) -> LibraryPageResponse:
    """Return one page of the caller's own library, with per-provider (RAWG/OpenCritic) ratings,
    the resolved genre, and PSN's own catalog rating/product id per game.

    Every entry is included, even ones no provider has enriched yet (all rating fields ``None``) --
    this is the finished-library view Librarian's ``/library`` page renders, distinct from
    ``GET /library/refresh/{run_id}``'s job-status polling. Hidden games are left out unless
    ``hidden=only`` asks for exactly them.

    :param q: Optional case-insensitive title substring filter.
    :param genre: Optional exact-match genre-name filter.
    :param sort: Which column to sort by.
    :param sort_dir: Sort direction; unresolved (``None``) values always sort last regardless.
    :param limit: Page size.
    :param offset: Number of matching rows to skip.
    :param hidden: ``exclude`` (the default) or ``only``.
    """
    library_repository: LibraryRepository = request.app.state.library_repository
    games, total = await library_repository.list_entries_with_enrichment(
        claims.sub, search=q, genre=genre, sort=sort, sort_dir=sort_dir, limit=limit, offset=offset, hidden=hidden
    )
    trophy_progress = await _trophy_progress(request, claims.sub)
    return LibraryPageResponse(
        games=[
            LibraryGameResponse(
                game_id=game.game_id,
                title=game.title,
                genre=game.genre,
                rawg_rating=game.rawg_rating,
                opencritic_rating=game.opencritic_rating,
                psn_rating=game.psn_rating,
                psn_product_id=game.psn_product_id,
                rawg_enriched=game.rawg_enriched,
                opencritic_enriched=game.opencritic_enriched,
                psn_enriched=game.psn_enriched,
                is_active=game.is_active,
                percent_completed=game.percent_completed if trophy_progress.state == TrophyProgressState.ON else None,
                source=game.source,
                cover_image_url=game.cover_image_url,
                platforms=list(game.platforms),
                trophy_match=game.trophy_match,
            )
            for game in games
        ],
        total=total,
        trophy_progress=trophy_progress,
        hidden_count=await library_repository.count_hidden(claims.sub),
    )


async def _trophy_progress(request: Request, sub: str) -> TrophyProgressResponse:
    repository: Repository = request.app.state.repository
    library_repository: LibraryRepository = request.app.state.library_repository
    link = await repository.get_link(sub)
    if link is None:
        return TrophyProgressResponse(state=TrophyProgressState.OFF, reason=TrophyProgressReason.NO_LINK)
    if link.harvest_trophies is not True:
        return TrophyProgressResponse(state=TrophyProgressState.OFF, reason=TrophyProgressReason.HARVEST_OFF)
    if not await library_repository.has_trophy_progress(sub):
        return TrophyProgressResponse(state=TrophyProgressState.PENDING, reason=TrophyProgressReason.NEVER_REFRESHED)
    return TrophyProgressResponse(state=TrophyProgressState.ON, reason=None)


@router.put(HIDDEN_PATH, status_code=HTTPStatus.NO_CONTENT, responses=NOT_FOUND_RESPONSES)
async def hide_game(
    request: Request, game_id: str, claims: Annotated[TokenClaims, Depends(require_bearer)]
) -> Response:
    """Hide one of the caller's games from their library and from collection candidacy.

    The counterpart to ``DELETE /library/manual/{game_id}`` refusing a PSN-sourced row: a hide survives
    every refresh because it is keyed independently of the entry, and it is undone by
    ``DELETE /library/{game_id}/hidden``. Idempotent.

    :raises fastapi.HTTPException: 404, if the caller holds no entry for that game.
    """
    library_repository: LibraryRepository = request.app.state.library_repository
    if not await library_repository.hide_entry(claims.sub, game_id):
        raise HTTPException(status_code=HTTPStatus.NOT_FOUND, detail=NOT_IN_LIBRARY_DETAIL)
    return Response(status_code=HTTPStatus.NO_CONTENT)


@router.delete(HIDDEN_PATH, status_code=HTTPStatus.NO_CONTENT, responses=BEARER_ERROR_RESPONSES)
async def unhide_game(
    request: Request, game_id: str, claims: Annotated[TokenClaims, Depends(require_bearer)]
) -> Response:
    """Unhide a game. Idempotent: always 204, even when it was not hidden."""
    library_repository: LibraryRepository = request.app.state.library_repository
    await library_repository.unhide_entry(claims.sub, game_id)
    return Response(status_code=HTTPStatus.NO_CONTENT)


@router.post(REFRESH_PATH, status_code=HTTPStatus.ACCEPTED, responses=BEARER_ERROR_RESPONSES)
async def refresh_library(
    request: Request, claims: Annotated[TokenClaims, Depends(require_bearer)]
) -> LibraryRefreshResponse:
    """Queue a library-refresh job for the caller's own PSN entitlements.

    :returns: The caller's live non-terminal run's id if one exists, otherwise a newly queued run's id --
        a non-terminal run that has gone stale (:data:`~curator.jobs.staleness.STALE_RUN_THRESHOLD`) is
        marked failed and superseded.
    :raises fastapi.HTTPException: 503, if the job queue isn't configured on this deployment.
    """
    job_runs_repository: JobRunsRepository = request.app.state.job_runs_repository
    active_run = await job_runs_repository.find_active_run(claims.sub, JOB_KIND_LIBRARY_REFRESH)
    if active_run is not None:
        reason = abandoned_run_reason(active_run, datetime.now(UTC), noun=LIBRARY_REFRESH_RUN_NOUN)
        if reason is None:
            return LibraryRefreshResponse(run_id=active_run.run_id)
        await job_runs_repository.mark_failed(active_run.run_id, reason)

    queue_publisher: QueuePublisher | None = request.app.state.queue_publisher
    if queue_publisher is None:
        raise HTTPException(status_code=HTTPStatus.SERVICE_UNAVAILABLE, detail=REFRESH_QUEUE_MISSING_DETAIL)

    async with recorded(request_recorder(request), claims.sub, ACTION_LIBRARY_REFRESH_REQUESTED) as entry:
        run_id = await queue_publisher.publish_library_refresh(claims.sub)
        entry.detail = run_id
    return LibraryRefreshResponse(run_id=run_id)


@router.get(REFRESH_RUN_PATH, responses=NOT_FOUND_RESPONSES)
async def get_library_refresh_status(
    request: Request, run_id: str, claims: Annotated[TokenClaims, Depends(require_bearer)]
) -> LibraryRefreshStatusResponse:
    """Poll the status of a previously queued library-refresh job.

    :returns: The run's current :class:`LibraryRefreshStatusResponse`.
    :raises fastapi.HTTPException: 404, if ``run_id`` doesn't exist or isn't the caller's own run.
    """
    job_runs_repository: JobRunsRepository = request.app.state.job_runs_repository
    run = await job_runs_repository.get(run_id)
    if run is None or run.kind != JOB_KIND_LIBRARY_REFRESH or run.identity_sub != claims.sub:
        raise HTTPException(status_code=HTTPStatus.NOT_FOUND, detail=REFRESH_RUN_NOT_FOUND_DETAIL)

    return LibraryRefreshStatusResponse(
        run_id=run.run_id, status=run.status, error=run.error, result_summary=run.result_summary
    )
