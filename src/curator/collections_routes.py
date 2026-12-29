from __future__ import annotations

from http import HTTPStatus
from typing import Annotated, Any, Final

import psycopg
from fastapi import APIRouter, Depends, HTTPException, Query, Request, Response
from pydantic import BaseModel

from curator.catalog.repository import CatalogRepository
from curator.collections.collection_orchestrator import CollectionOrchestrator, CollectionResult
from curator.collections.collection_spec import (
    CAPACITY_FILL_KIND,
    COLLECTION_KINDS,
    FILTER_LIST_KIND,
    CollectionSpec,
    spec_snapshot,
)
from curator.collections.filter_predicate import FilterPredicate, parse_predicate, predicate_to_dict
from curator.collections.game_candidate import GameCandidate
from curator.collections.repository import (
    DEFAULT_PAGE_LIMIT,
    VISIBILITIES,
    VISIBILITY_PRIVATE,
    VISIBILITY_PUBLIC,
    VISIBILITY_UNLISTED,
    CollectionDefinition,
    CollectionItem,
    CollectionItemSortField,
    CollectionsRepository,
)
from curator.deps import require_bearer
from curator.openapi_responses import (
    BAD_REQUEST_OR_CONFLICT_RESPONSES,
    BAD_REQUEST_OR_NOT_FOUND_OR_CONFLICT_RESPONSES,
    BAD_REQUEST_OR_NOT_FOUND_RESPONSES,
    BAD_REQUEST_RESPONSES,
    BEARER_ERROR_RESPONSES,
    NOT_FOUND_RESPONSES,
)
from curator.query_params import NO_OFFSET, SEARCH_PARAM, SORT_DIR_PARAM, SortDirection
from curator.token_validation import TokenClaims

COLLECTIONS_TAG: Final = "collections"
COLLECTIONS_PATH: Final = "/collections"
PREVIEW_PATH: Final = COLLECTIONS_PATH + "/preview"
FOLLOWED_PATH: Final = COLLECTIONS_PATH + "/followed"
DEFINITION_PATH: Final = COLLECTIONS_PATH + "/{definition_id}"
DEFINITION_ITEMS_PATH: Final = DEFINITION_PATH + "/items"
DEFINITION_ITEM_PATH: Final = DEFINITION_ITEMS_PATH + "/{game_id}"
VISIBILITY_PATH: Final = DEFINITION_PATH + "/visibility"
FOLLOW_PATH: Final = DEFINITION_PATH + "/follow"
RUNS_PATH: Final = DEFINITION_PATH + "/runs"

router = APIRouter(tags=[COLLECTIONS_TAG])

MAX_PAGE_LIMIT: Final = 100
DETAIL_PAGE_SIZE: Final = 50

INVALID_KIND_DETAIL: Final = f"kind must be '{CAPACITY_FILL_KIND}' or '{FILTER_LIST_KIND}'."
INVALID_VISIBILITY_DETAIL: Final = (
    f'visibility must be "{VISIBILITY_PRIVATE}", "{VISIBILITY_UNLISTED}", or "{VISIBILITY_PUBLIC}".'
)
DEFINITION_NOT_FOUND_DETAIL: Final = "Collection definition not found."
UNKNOWN_CONSOLE_DETAIL: Final = "Unknown console_id {console_id!r} for this user."
UNKNOWN_EXCLUDED_CONSOLES_DETAIL: Final = (
    "Unknown console_id(s) for this user in exclude_installed_on: {console_ids!r}."
)
UNKNOWN_INSTALL_TARGET_DETAIL: Final = "Unknown install_target_console_id {console_id!r} for this user."
DUPLICATE_NAME_DETAIL: Final = "You already have a collection named {name!r}."
GAME_IDS_NOT_UUIDS_DETAIL: Final = "game_ids must be UUIDs."
UNKNOWN_GAME_IDS_DETAIL: Final = "Unknown game_ids: {game_ids}."
GAME_ID_SEPARATOR: Final = ", "
NOT_A_MEMBER_DETAIL: Final = "That title is not in this collection."
OWN_COLLECTION_FOLLOW_DETAIL: Final = "Cannot follow your own collection."

NAME_FIELD: Final = "name"
DESCRIPTION_FIELD: Final = "description"
INSTALL_TARGET_FIELD: Final = "install_target_console_id"


def unknown_console_detail(console_id: str) -> str:
    return UNKNOWN_CONSOLE_DETAIL.format(console_id=console_id)


def unknown_excluded_consoles_detail(console_ids: list[str]) -> str:
    return UNKNOWN_EXCLUDED_CONSOLES_DETAIL.format(console_ids=console_ids)


def unknown_install_target_detail(console_id: str) -> str:
    return UNKNOWN_INSTALL_TARGET_DETAIL.format(console_id=console_id)


def duplicate_name_detail(name: str) -> str:
    return DUPLICATE_NAME_DETAIL.format(name=name)


def unknown_game_ids_detail(game_ids: list[str]) -> str:
    return UNKNOWN_GAME_IDS_DETAIL.format(game_ids=GAME_ID_SEPARATOR.join(sorted(set(game_ids))))


def _parse_filter_predicate(raw: dict[str, Any] | None) -> FilterPredicate | None:
    if raw is None:
        return None
    try:
        return parse_predicate(raw)
    except ValueError as exc:
        raise HTTPException(status_code=HTTPStatus.BAD_REQUEST, detail=str(exc)) from exc


class CollectionSpecRequest(BaseModel):
    kind: str
    console_id: str | None = None
    genre_filter: list[str] = []
    min_score: float | None = None
    aaa_tier_filter: str | None = None
    filter_predicate: dict[str, Any] | None = None
    include_inactive: bool = False
    min_percent_completed: int | None = None
    sort_order: str | None = None
    exclude_installed_on: list[str] = []


class CollectionGameResponse(BaseModel):
    game_id: str
    title: str
    genre: str | None
    aaa_tier: str | None
    franchise: str | None
    composite_score: float | None
    rank_score: int
    size_gb: float
    size_source: str
    percent_completed: int | None


class IgnoredFilterResponse(BaseModel):
    filter: str
    reason: str


class CollectionPreviewResponse(BaseModel):
    included: list[CollectionGameResponse]
    excluded: list[CollectionGameResponse]
    included_total: int
    excluded_total: int
    included_game_ids: list[str]
    used_gb: float | None
    ignored_filters: list[IgnoredFilterResponse] = []
    excluded_for_missing_trophy_data: int = 0


@router.post(PREVIEW_PATH, responses=BAD_REQUEST_RESPONSES)
async def preview_collection(
    request: Request,
    spec: CollectionSpecRequest,
    claims: Annotated[TokenClaims, Depends(require_bearer)],
    limit: Annotated[int, Query(ge=1, le=MAX_PAGE_LIMIT)] = DEFAULT_PAGE_LIMIT,
    offset: Annotated[int, Query(ge=NO_OFFSET)] = NO_OFFSET,
) -> CollectionPreviewResponse:
    """Generate a collection from an inline spec for the caller's own library, without persisting it.

    **Capped per request rather than paged from storage, deliberately.** This endpoint computes a result
    set instead of querying one, and its whole contract is that it persists nothing -- so there is no row
    a later page could be served from, and adding one to make paging symmetric with a stored read would
    undo the property the endpoint exists for. The generation runs in full either way; only the response
    is capped. Unbounded, an ADVENTURE filter serialised 878 games into one body and the client rendered
    every one of them.

    :param limit: Page size, applied to ``included`` and ``excluded`` alike.
    :param offset: How many entries of each list to skip.
    :returns: The generated :class:`CollectionPreviewResponse`.
    :raises fastapi.HTTPException: 400, if ``kind`` is invalid or (for ``"capacity_fill"``) ``console_id``
        is missing or unknown.
    """
    if spec.kind not in COLLECTION_KINDS:
        raise HTTPException(status_code=HTTPStatus.BAD_REQUEST, detail=INVALID_KIND_DETAIL)

    filter_predicate = _parse_filter_predicate(spec.filter_predicate)
    orchestrator: CollectionOrchestrator = request.app.state.collection_orchestrator
    catalog_repository: CatalogRepository = request.app.state.catalog_repository
    size_estimates = await catalog_repository.get_size_estimates()

    try:
        result = await orchestrator.generate(
            claims.sub,
            CollectionSpec(
                kind=spec.kind,
                console_id=spec.console_id,
                genre_filter=tuple(spec.genre_filter),
                min_score=spec.min_score,
                aaa_tier_filter=spec.aaa_tier_filter,
                filter_predicate=filter_predicate,
                include_inactive=spec.include_inactive,
                min_percent_completed=spec.min_percent_completed,
                sort_order=spec.sort_order,
                exclude_installed_on=tuple(spec.exclude_installed_on),
            ),
            size_estimates=size_estimates,
        )
    except ValueError as exc:
        raise HTTPException(status_code=HTTPStatus.BAD_REQUEST, detail=str(exc)) from exc

    return CollectionPreviewResponse(
        included=[_to_response(candidate) for candidate in result.included[offset : offset + limit]],
        excluded=[_to_response(candidate) for candidate in result.excluded[offset : offset + limit]],
        included_total=len(result.included),
        excluded_total=len(result.excluded),
        included_game_ids=[candidate.game_id for candidate in result.included],
        used_gb=result.used_gb,
        ignored_filters=_ignored_filters(result),
        excluded_for_missing_trophy_data=result.excluded_for_missing_trophy_data,
    )


def _ignored_filters(result: CollectionResult) -> list[IgnoredFilterResponse]:
    return [IgnoredFilterResponse(filter=item.filter, reason=item.reason) for item in result.ignored_filters]


def _to_response(candidate: GameCandidate) -> CollectionGameResponse:
    return CollectionGameResponse(
        game_id=candidate.game_id,
        title=candidate.title,
        genre=candidate.genre,
        aaa_tier=candidate.aaa_tier,
        franchise=candidate.franchise,
        composite_score=candidate.composite_score,
        rank_score=candidate.rank_score,
        size_gb=candidate.size_gb,
        size_source=candidate.size_source,
        percent_completed=candidate.percent_completed,
    )


class SaveDefinitionRequest(BaseModel):
    name: str
    kind: str = FILTER_LIST_KIND
    description: str | None = None
    game_ids: list[str] = []
    console_id: str | None = None
    genre_filter: list[str] = []
    min_score: float | None = None
    aaa_tier_filter: str | None = None
    filter_predicate: dict[str, Any] | None = None
    include_inactive: bool = False
    min_percent_completed: int | None = None
    sort_order: str | None = None
    exclude_installed_on: list[str] = []
    install_target_console_id: str | None = None


class UpdateDefinitionRequest(BaseModel):
    name: str | None = None
    description: str | None = None
    game_ids: list[str] | None = None
    install_target_console_id: str | None = None


class DefinitionResponse(BaseModel):
    definition_id: str
    name: str
    description: str | None
    kind: str
    console_id: str | None
    genre_filter: list[str]
    min_score: float | None
    aaa_tier_filter: str | None
    filter_predicate: dict[str, Any] | None
    include_inactive: bool
    min_percent_completed: int | None
    sort_order: str | None
    exclude_installed_on: list[str]
    install_target_console_id: str | None
    visibility: str
    share_slug: str | None
    item_count: int


class VisibilityUpdateRequest(BaseModel):
    visibility: str


class CollectionItemResponse(BaseModel):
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


class DefinitionDetailResponse(DefinitionResponse):
    items: list[CollectionItemResponse]


class CollectionItemsPageResponse(BaseModel):
    items: list[CollectionItemResponse]
    total: int


class CollectionRunResponse(BaseModel):
    run_id: str
    included: list[CollectionGameResponse]
    excluded: list[CollectionGameResponse]
    included_total: int
    excluded_total: int
    included_game_ids: list[str]
    used_gb: float | None
    ignored_filters: list[IgnoredFilterResponse] = []
    excluded_for_missing_trophy_data: int = 0


@router.post(COLLECTIONS_PATH, status_code=HTTPStatus.CREATED, responses=BAD_REQUEST_OR_CONFLICT_RESPONSES)
async def save_definition(
    request: Request, body: SaveDefinitionRequest, claims: Annotated[TokenClaims, Depends(require_bearer)]
) -> DefinitionResponse:
    """Save a named collection for the caller, freezing ``game_ids`` as its membership.

    ``console_id`` is validated against the caller's own consoles here rather than only at run time --
    otherwise a definition naming someone else's (or a nonexistent) console saves cleanly and fails much
    later, on the first run, with a confusing 400.

    :returns: The saved :class:`DefinitionResponse`.
    :raises fastapi.HTTPException: 400, if ``kind`` is invalid, ``console_id`` is not the caller's, or a
        game id is unknown; 409, if the caller already has a collection with this name.
    """
    if body.kind not in COLLECTION_KINDS:
        raise HTTPException(status_code=HTTPStatus.BAD_REQUEST, detail=INVALID_KIND_DETAIL)

    filter_predicate = _parse_filter_predicate(body.filter_predicate)
    collections_repository: CollectionsRepository = request.app.state.collections_repository

    if body.console_id is not None or body.exclude_installed_on or body.install_target_console_id is not None:
        consoles = await collections_repository.list_user_consoles(claims.sub)
        owned_console_ids = {console.console_id for console in consoles}
        if body.console_id is not None and body.console_id not in owned_console_ids:
            raise HTTPException(status_code=HTTPStatus.BAD_REQUEST, detail=unknown_console_detail(body.console_id))
        unknown_exclusions = [cid for cid in body.exclude_installed_on if cid not in owned_console_ids]
        if unknown_exclusions:
            raise HTTPException(
                status_code=HTTPStatus.BAD_REQUEST, detail=unknown_excluded_consoles_detail(unknown_exclusions)
            )
        if body.install_target_console_id is not None and body.install_target_console_id not in owned_console_ids:
            raise HTTPException(
                status_code=HTTPStatus.BAD_REQUEST,
                detail=unknown_install_target_detail(body.install_target_console_id),
            )

    game_ids = _normalize_game_ids(body.game_ids)
    await _reject_unknown_games(collections_repository, game_ids)

    try:
        definition_id = await collections_repository.save_definition(
            claims.sub,
            body.name,
            CollectionSpec(
                kind=body.kind,
                console_id=body.console_id,
                genre_filter=tuple(body.genre_filter),
                min_score=body.min_score,
                aaa_tier_filter=body.aaa_tier_filter,
                filter_predicate=filter_predicate,
                include_inactive=body.include_inactive,
                min_percent_completed=body.min_percent_completed,
                sort_order=body.sort_order,
                exclude_installed_on=tuple(body.exclude_installed_on),
            ),
            description=body.description,
            game_ids=game_ids,
            install_target_console_id=body.install_target_console_id,
        )
    except psycopg.errors.UniqueViolation as exc:
        raise HTTPException(status_code=HTTPStatus.CONFLICT, detail=duplicate_name_detail(body.name)) from exc

    saved = await collections_repository.get_definition(claims.sub, definition_id)
    assert saved is not None
    return _definition_to_response(saved)


def _normalize_game_ids(game_ids: list[str]) -> tuple[str, ...]:
    return tuple(game_id.strip().lower() for game_id in game_ids)


async def _reject_unknown_games(collections_repository: CollectionsRepository, game_ids: tuple[str, ...]) -> None:
    if not game_ids:
        return
    try:
        known = await collections_repository.existing_game_ids(game_ids)
    except psycopg.errors.InvalidTextRepresentation as exc:
        raise HTTPException(status_code=HTTPStatus.BAD_REQUEST, detail=GAME_IDS_NOT_UUIDS_DETAIL) from exc

    unknown = [game_id for game_id in game_ids if game_id not in known]
    if unknown:
        raise HTTPException(status_code=HTTPStatus.BAD_REQUEST, detail=unknown_game_ids_detail(unknown))


@router.get(COLLECTIONS_PATH, responses=BEARER_ERROR_RESPONSES)
async def list_definitions(
    request: Request, claims: Annotated[TokenClaims, Depends(require_bearer)]
) -> list[DefinitionResponse]:
    """List the caller's saved collection definitions.

    :returns: The caller's :class:`DefinitionResponse` list, newest first.
    """
    collections_repository: CollectionsRepository = request.app.state.collections_repository
    definitions = await collections_repository.list_definitions(claims.sub)
    return [_definition_to_response(definition) for definition in definitions]


@router.get(FOLLOWED_PATH, responses=BEARER_ERROR_RESPONSES)
async def list_followed_collections(
    request: Request, claims: Annotated[TokenClaims, Depends(require_bearer)]
) -> list[DefinitionResponse]:
    """List every collection the caller follows, most recently followed first.

    Registered here, before ``@router.get("/{definition_id}")`` below, deliberately -- FastAPI/Starlette
    matches routes in registration order, and ``{definition_id}`` would otherwise swallow a literal
    request for ``GET /collections/followed`` (matching ``definition_id="followed"``) before this route
    ever got a chance to run.
    """
    collections_repository: CollectionsRepository = request.app.state.collections_repository
    definitions = await collections_repository.list_followed_collections(claims.sub)
    return [_definition_to_response(definition) for definition in definitions]


@router.get(DEFINITION_PATH, responses=NOT_FOUND_RESPONSES)
async def get_definition(
    request: Request, definition_id: str, claims: Annotated[TokenClaims, Depends(require_bearer)]
) -> DefinitionDetailResponse:
    """Return one of the caller's collections together with the *first page* of its stored membership.

    ``item_count`` carries the real total; ``GET /collections/{definition_id}/items`` serves every page.

    :returns: The :class:`DefinitionDetailResponse`, items in rank order.
    :raises fastapi.HTTPException: 404, if the collection doesn't exist or isn't the caller's own.
    """
    collections_repository: CollectionsRepository = request.app.state.collections_repository
    definition = await collections_repository.get_definition(claims.sub, definition_id)
    if definition is None:
        raise HTTPException(status_code=HTTPStatus.NOT_FOUND, detail=DEFINITION_NOT_FOUND_DETAIL)

    items, _ = await collections_repository.list_definition_items_page(definition_id, limit=DETAIL_PAGE_SIZE)
    return DefinitionDetailResponse(
        **_definition_to_response(definition).model_dump(),
        items=[_to_item_response(item) for item in items],
    )


@router.get(DEFINITION_ITEMS_PATH, responses=NOT_FOUND_RESPONSES)
async def get_definition_items(
    request: Request,
    definition_id: str,
    claims: Annotated[TokenClaims, Depends(require_bearer)],
    search: Annotated[str | None, Query(alias=SEARCH_PARAM)] = None,
    genre: Annotated[str | None, Query()] = None,
    sort: Annotated[CollectionItemSortField, Query()] = CollectionItemSortField.RANK,
    sort_dir: Annotated[SortDirection, Query(alias=SORT_DIR_PARAM)] = SortDirection.ASC,
    limit: Annotated[int, Query(ge=1, le=MAX_PAGE_LIMIT)] = DEFAULT_PAGE_LIMIT,
    offset: Annotated[int, Query(ge=NO_OFFSET)] = NO_OFFSET,
) -> CollectionItemsPageResponse:
    """Return one filtered, sorted page of a collection's membership.

    Sorting by anything other than ``rank`` reorders a bin-packed set; it does not repack it.

    :param search: Optional case-insensitive title substring filter.
    :param genre: Optional exact-match resolved-genre filter.
    :param sort: Which column to sort by; unresolved (``None``) values sort last in both directions.
    :param sort_dir: Sort direction.
    :param limit: Page size.
    :param offset: Number of matching items to skip.
    :raises fastapi.HTTPException: 404, if the collection doesn't exist or isn't the caller's own.
    """
    collections_repository: CollectionsRepository = request.app.state.collections_repository
    definition = await collections_repository.get_definition(claims.sub, definition_id)
    if definition is None:
        raise HTTPException(status_code=HTTPStatus.NOT_FOUND, detail=DEFINITION_NOT_FOUND_DETAIL)

    items, total = await collections_repository.list_definition_items_page(
        definition_id, search=search, genre=genre, sort=sort, sort_dir=sort_dir, limit=limit, offset=offset
    )
    return CollectionItemsPageResponse(items=[_to_item_response(item) for item in items], total=total)


@router.delete(DEFINITION_ITEM_PATH, status_code=HTTPStatus.NO_CONTENT, responses=NOT_FOUND_RESPONSES)
async def remove_definition_item(
    request: Request, definition_id: str, game_id: str, claims: Annotated[TokenClaims, Depends(require_bearer)]
) -> Response:
    """Remove one title from a collection, leaving the rest of its membership untouched.

    :raises fastapi.HTTPException: 404, if the collection doesn't exist, isn't the caller's own, or doesn't
        contain that game.
    """
    collections_repository: CollectionsRepository = request.app.state.collections_repository
    definition = await collections_repository.get_definition(claims.sub, definition_id)
    if definition is None:
        raise HTTPException(status_code=HTTPStatus.NOT_FOUND, detail=DEFINITION_NOT_FOUND_DETAIL)

    if not await collections_repository.remove_definition_item(definition_id, game_id):
        raise HTTPException(status_code=HTTPStatus.NOT_FOUND, detail=NOT_A_MEMBER_DETAIL)
    return Response(status_code=HTTPStatus.NO_CONTENT)


@router.patch(DEFINITION_PATH, responses=BAD_REQUEST_OR_NOT_FOUND_OR_CONFLICT_RESPONSES)
async def update_definition(
    request: Request,
    definition_id: str,
    body: UpdateDefinitionRequest,
    claims: Annotated[TokenClaims, Depends(require_bearer)],
) -> DefinitionDetailResponse:
    """Rename a collection, change its description, and/or replace its membership.

    Which fields were actually supplied is read from ``model_fields_set`` rather than by testing for
    ``None`` -- otherwise there would be no way to clear a description, since an explicit ``null`` and an
    omitted field would look identical.

    :returns: The updated :class:`DefinitionDetailResponse`.
    :raises fastapi.HTTPException: 404, if the collection doesn't exist or isn't the caller's own; 400, if
        a game id is unknown; 409, if the new name collides with another of the caller's collections.
    """
    collections_repository: CollectionsRepository = request.app.state.collections_repository
    definition = await collections_repository.get_definition(claims.sub, definition_id)
    if definition is None:
        raise HTTPException(status_code=HTTPStatus.NOT_FOUND, detail=DEFINITION_NOT_FOUND_DETAIL)

    supplied = body.model_fields_set
    name = body.name if NAME_FIELD in supplied and body.name is not None else definition.name
    description = body.description if DESCRIPTION_FIELD in supplied else definition.description

    game_ids = None if body.game_ids is None else _normalize_game_ids(body.game_ids)
    if game_ids is not None:
        await _reject_unknown_games(collections_repository, game_ids)

    retarget = INSTALL_TARGET_FIELD in supplied
    if retarget and body.install_target_console_id is not None:
        consoles = await collections_repository.list_user_consoles(claims.sub)
        if body.install_target_console_id not in {console.console_id for console in consoles}:
            raise HTTPException(
                status_code=HTTPStatus.BAD_REQUEST,
                detail=unknown_install_target_detail(body.install_target_console_id),
            )

    try:
        await collections_repository.update_definition(
            definition_id,
            name=name,
            description=description,
            game_ids=game_ids,
            install_target_console_id=body.install_target_console_id,
            retarget_install_console=retarget,
        )
    except psycopg.errors.UniqueViolation as exc:
        raise HTTPException(status_code=HTTPStatus.CONFLICT, detail=duplicate_name_detail(name)) from exc

    updated_definition = await collections_repository.get_definition(claims.sub, definition_id)
    assert updated_definition is not None
    items = await collections_repository.list_definition_items(definition_id)
    return DefinitionDetailResponse(
        **_definition_to_response(updated_definition).model_dump(), items=[_to_item_response(item) for item in items]
    )


@router.put(VISIBILITY_PATH, responses=BAD_REQUEST_OR_NOT_FOUND_RESPONSES)
async def set_visibility(
    request: Request,
    definition_id: str,
    body: VisibilityUpdateRequest,
    claims: Annotated[TokenClaims, Depends(require_bearer)],
) -> DefinitionResponse:
    """Change a collection's visibility. ``share_slug`` (already assigned at creation regardless of
    visibility -- see migration 0019) starts working as a public link the moment this leaves
    ``"private"``, and stops the moment it's set back.

    :raises fastapi.HTTPException: 404, if the collection doesn't exist or isn't the caller's own; 400, if
        ``visibility`` isn't ``"private"``/``"unlisted"``/``"public"``.
    """
    if body.visibility not in VISIBILITIES:
        raise HTTPException(status_code=HTTPStatus.BAD_REQUEST, detail=INVALID_VISIBILITY_DETAIL)

    collections_repository: CollectionsRepository = request.app.state.collections_repository
    updated = await collections_repository.set_definition_visibility(claims.sub, definition_id, body.visibility)
    if updated is None:
        raise HTTPException(status_code=HTTPStatus.NOT_FOUND, detail=DEFINITION_NOT_FOUND_DETAIL)
    return _definition_to_response(updated)


@router.delete(DEFINITION_PATH, status_code=HTTPStatus.NO_CONTENT, responses=NOT_FOUND_RESPONSES)
async def delete_definition(
    request: Request, definition_id: str, claims: Annotated[TokenClaims, Depends(require_bearer)]
) -> Response:
    """Delete one of the caller's collections, along with its items and run history.

    :returns: 204.
    :raises fastapi.HTTPException: 404, if the collection doesn't exist or isn't the caller's own.
    """
    collections_repository: CollectionsRepository = request.app.state.collections_repository
    if not await collections_repository.delete_definition(claims.sub, definition_id):
        raise HTTPException(status_code=HTTPStatus.NOT_FOUND, detail=DEFINITION_NOT_FOUND_DETAIL)
    return Response(status_code=HTTPStatus.NO_CONTENT)


@router.post(FOLLOW_PATH, status_code=HTTPStatus.NO_CONTENT, responses=BAD_REQUEST_OR_NOT_FOUND_RESPONSES)
async def follow_definition(
    request: Request, definition_id: str, claims: Annotated[TokenClaims, Depends(require_bearer)]
) -> Response:
    """Follow a collection that isn't the caller's own.

    :raises fastapi.HTTPException: 404, if the collection doesn't exist or is currently ``"private"`` --
        the two are indistinguishable here, matching :meth:`~curator.collections.repository
        .CollectionsRepository.get_definition_by_share_slug`'s reasoning. 400, if the caller owns it (a
        collection you own is never something you follow).
    """
    collections_repository: CollectionsRepository = request.app.state.collections_repository
    definition = await collections_repository.get_definition_any_owner(definition_id)
    if definition is None or definition.visibility == VISIBILITY_PRIVATE:
        raise HTTPException(status_code=HTTPStatus.NOT_FOUND, detail=DEFINITION_NOT_FOUND_DETAIL)
    if definition.identity_sub == claims.sub:
        raise HTTPException(status_code=HTTPStatus.BAD_REQUEST, detail=OWN_COLLECTION_FOLLOW_DETAIL)

    await collections_repository.follow_collection(claims.sub, definition_id)
    return Response(status_code=HTTPStatus.NO_CONTENT)


@router.delete(FOLLOW_PATH, status_code=HTTPStatus.NO_CONTENT, responses=BEARER_ERROR_RESPONSES)
async def unfollow_definition(
    request: Request, definition_id: str, claims: Annotated[TokenClaims, Depends(require_bearer)]
) -> Response:
    """Unfollow a collection. Idempotent -- always 204, even if it wasn't followed, doesn't exist, or has
    since been made private (unfollowing must always be possible, unlike following)."""
    collections_repository: CollectionsRepository = request.app.state.collections_repository
    await collections_repository.unfollow_collection(claims.sub, definition_id)
    return Response(status_code=HTTPStatus.NO_CONTENT)


@router.post(RUNS_PATH, status_code=HTTPStatus.CREATED, responses=BAD_REQUEST_OR_NOT_FOUND_RESPONSES)
async def run_definition(
    request: Request,
    definition_id: str,
    claims: Annotated[TokenClaims, Depends(require_bearer)],
    limit: Annotated[int, Query(ge=1, le=MAX_PAGE_LIMIT)] = DEFAULT_PAGE_LIMIT,
    offset: Annotated[int, Query(ge=NO_OFFSET)] = NO_OFFSET,
) -> CollectionRunResponse:
    """Generate and persist a run against one of the caller's saved definitions.

    This is a *proposal*, not an edit: it re-evaluates the saved spec against the caller's current library
    and records the outcome as run history, leaving the collection's stored membership untouched. Adopting
    a proposal is an explicit ``PATCH /collections/{id}`` with the game ids the caller wants to keep.

    :returns: The persisted :class:`CollectionRunResponse`.
    :raises fastapi.HTTPException: 404, if ``definition_id`` doesn't exist or isn't the caller's own; 400,
        if the saved definition is a ``capacity_fill`` whose console no longer exists.
    """
    collections_repository: CollectionsRepository = request.app.state.collections_repository
    definition = await collections_repository.get_definition(claims.sub, definition_id)
    if definition is None:
        raise HTTPException(status_code=HTTPStatus.NOT_FOUND, detail=DEFINITION_NOT_FOUND_DETAIL)

    orchestrator: CollectionOrchestrator = request.app.state.collection_orchestrator
    catalog_repository: CatalogRepository = request.app.state.catalog_repository
    size_estimates = await catalog_repository.get_size_estimates()
    spec = definition.to_spec()

    try:
        result = await orchestrator.generate(claims.sub, spec, size_estimates=size_estimates)
    except ValueError as exc:
        raise HTTPException(status_code=HTTPStatus.BAD_REQUEST, detail=str(exc)) from exc

    run_id = await collections_repository.save_run(
        claims.sub, definition_id, spec_snapshot(spec), list(result.included), list(result.excluded)
    )

    return CollectionRunResponse(
        run_id=run_id,
        included=[_to_response(candidate) for candidate in result.included[offset : offset + limit]],
        excluded=[_to_response(candidate) for candidate in result.excluded[offset : offset + limit]],
        included_total=len(result.included),
        excluded_total=len(result.excluded),
        included_game_ids=[candidate.game_id for candidate in result.included],
        used_gb=result.used_gb,
        ignored_filters=_ignored_filters(result),
        excluded_for_missing_trophy_data=result.excluded_for_missing_trophy_data,
    )


def _definition_to_response(definition: CollectionDefinition) -> DefinitionResponse:
    return DefinitionResponse(
        definition_id=definition.definition_id,
        name=definition.name,
        description=definition.description,
        kind=definition.kind,
        console_id=definition.console_id,
        genre_filter=list(definition.genre_filter),
        min_score=definition.min_score,
        aaa_tier_filter=definition.aaa_tier_filter,
        filter_predicate=predicate_to_dict(definition.filter_predicate)
        if definition.filter_predicate is not None
        else None,
        include_inactive=definition.include_inactive,
        min_percent_completed=definition.min_percent_completed,
        sort_order=definition.sort_order,
        exclude_installed_on=list(definition.exclude_installed_on),
        install_target_console_id=definition.install_target_console_id,
        visibility=definition.visibility,
        share_slug=definition.share_slug,
        item_count=definition.item_count,
    )


def _to_item_response(item: CollectionItem) -> CollectionItemResponse:
    return CollectionItemResponse(
        game_id=item.game_id,
        rank=item.rank,
        title=item.title,
        franchise=item.franchise,
        genre=item.genre,
        aaa_tier=item.aaa_tier,
        critical_score=item.critical_score,
        oc_score=item.oc_score,
        psn_rating=item.psn_rating,
        cover_image_url=item.cover_image_url,
        owner_has_access=item.owner_has_access,
        installed_on_target=item.installed_on_target,
    )
