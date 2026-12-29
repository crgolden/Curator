from __future__ import annotations

import re
from collections.abc import Callable
from http import HTTPStatus
from typing import Annotated, Final

from fastapi import APIRouter, Depends, HTTPException, Query, Request, Response
from pydantic import BaseModel

from curator.audit.recorded import recorded, request_recorder
from curator.audit.repository import (
    ACTION_FOLLOWED,
    ACTION_PROFILE_LOOKUP,
    ACTION_UNFOLLOWED,
    OUTCOME_FAILED,
    AccountActionLogRepository,
)
from curator.collections.repository import VISIBILITY_PUBLIC, CollectionsRepository
from curator.deps import require_bearer
from curator.library.repository import LibraryRepository, LibrarySortField
from curator.library_routes import DEFAULT_LIBRARY_LIMIT, MAX_LIBRARY_LIMIT, LibraryGenresResponse
from curator.openapi_responses import (
    BAD_REQUEST_OR_NOT_FOUND_RESPONSES,
    BAD_REQUEST_RESPONSES,
    BEARER_ERROR_RESPONSES,
    NOT_FOUND_RESPONSES,
)
from curator.persistence.follow_repository import FollowEdge, FollowRepository
from curator.persistence.profile_link_repository import ProfileLink, ProfileLinkRepository, profile_link_url
from curator.persistence.profile_repository import ProfileRepository, ProfileSettings
from curator.persistence.repository import LinkRecord, Repository
from curator.psn.errors import PsnAuthError
from curator.psn.models import TrophyCounts
from curator.psn.social_client import SocialClientFactory
from curator.psn.trophy_client import TrophyClientFactory
from curator.query_params import NO_OFFSET, SORT_DIR_PARAM, SortDirection
from curator.token_validation import TokenClaims
from curator.trophy_routes import TrophyCountsResponse

PROFILE_TAG: Final = "profile"
PROFILE_SETTINGS_PATH: Final = "/me/profile-settings"
PROFILE_LINK_SITES_PATH: Final = "/me/profile-link-sites"
PROFILE_LINKS_PATH: Final = "/me/profile-links"
PROFILE_LINK_PATH: Final = PROFILE_LINKS_PATH + "/{site_key}"
USER_PATH: Final = "/users/{sub}"
USER_PROFILE_PATH: Final = USER_PATH + "/profile"
USER_FOLLOW_PATH: Final = USER_PATH + "/follow"
USER_FOLLOWERS_PATH: Final = USER_PATH + "/followers"
USER_FOLLOWING_PATH: Final = USER_PATH + "/following"
USER_LIBRARY_PATH: Final = USER_PATH + "/library"
USER_LIBRARY_GENRES_PATH: Final = USER_LIBRARY_PATH + "/genres"
USER_COLLECTIONS_PATH: Final = USER_PATH + "/collections"

router = APIRouter(tags=[PROFILE_TAG])

DEFAULT_FOLLOWS_LIMIT: Final = 50
MAX_FOLLOWS_LIMIT: Final = 200

MIN_HANDLE_LENGTH: Final = 3
MAX_HANDLE_LENGTH: Final = 16
HANDLE_PUNCTUATION: Final = "_-"
_HANDLE_PATTERN: Final = re.compile(rf"[A-Za-z0-9{HANDLE_PUNCTUATION}]{{{MIN_HANDLE_LENGTH},{MAX_HANDLE_LENGTH}}}")

_USER_NOT_FOUND_DETAIL: Final = "User not found."
UNKNOWN_SITE_DETAIL: Final = "Unknown site."
INVALID_HANDLE_DETAIL: Final = (
    f"Handle must be {MIN_HANDLE_LENGTH}-{MAX_HANDLE_LENGTH} characters: letters, digits, - or _."
)
SELF_FOLLOW_DETAIL: Final = "Cannot follow yourself."
SECTION_NOT_PUBLIC_DETAIL: Final = "This section of the user's profile is not public."

_TROPHIES_LOOKUP: Final = "trophies"
_IDENTITY_LOOKUP: Final = "identity"


class ProfileSettingsResponse(BaseModel):
    is_public: bool
    show_library: bool
    show_collections: bool
    show_trophies: bool
    show_identity: bool


class ProfileSettingsRequest(BaseModel):
    is_public: bool
    show_library: bool
    show_collections: bool
    show_trophies: bool
    show_identity: bool


class ProfileTrophySummaryResponse(BaseModel):
    level: int
    tier: int
    earned: TrophyCountsResponse


class ProfileIdentityResponse(BaseModel):
    online_id: str


class PublicProfileResponse(BaseModel):
    sub: str
    psn_account_id: str | None
    is_public: bool
    viewer_is_owner: bool
    viewer_is_following: bool
    follower_count: int
    following_count: int
    library_visible: bool
    collections_visible: bool
    trophies: ProfileTrophySummaryResponse | None
    identity: ProfileIdentityResponse | None
    created_at: str
    library_count: int | None
    collections_count: int | None
    trophies_hidden_by_owner_setting: bool
    profile_links: list[ProfileLinkResponse]


class ProfileLinkSiteResponse(BaseModel):
    site_key: str
    display_name: str


class ProfileLinkResponse(BaseModel):
    site_key: str
    display_name: str
    handle: str
    url: str


class ProfileLinkRequest(BaseModel):
    handle: str


class FollowListEntryResponse(BaseModel):
    sub: str
    psn_account_id: str | None
    followed_at: str


class FollowListResponse(BaseModel):
    entries: list[FollowListEntryResponse]
    total: int


class ProfileLibraryGameResponse(BaseModel):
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
    cover_image_url: str | None
    platforms: list[str] = []


class ProfileLibraryPageResponse(BaseModel):
    games: list[ProfileLibraryGameResponse]
    total: int


class ProfileDefinitionResponse(BaseModel):
    definition_id: str
    name: str
    kind: str
    console_id: str | None
    item_count: int


@router.get(PROFILE_SETTINGS_PATH, responses=BEARER_ERROR_RESPONSES)
async def get_my_profile_settings(
    request: Request, claims: Annotated[TokenClaims, Depends(require_bearer)]
) -> ProfileSettingsResponse:
    """Return the caller's own profile display-visibility toggles.

    Always answerable -- never 404s, even for a caller who has never visited profile settings.
    """
    profile_repository: ProfileRepository = request.app.state.profile_repository
    settings = await profile_repository.get_settings(claims.sub)
    return _settings_response(settings)


@router.put(PROFILE_SETTINGS_PATH, responses=BEARER_ERROR_RESPONSES)
async def set_my_profile_settings(
    body: ProfileSettingsRequest, request: Request, claims: Annotated[TokenClaims, Depends(require_bearer)]
) -> ProfileSettingsResponse:
    """Set the caller's own profile display-visibility toggles.

    No PSN-link precondition -- these toggles are meaningful even before/without a link.
    """
    profile_repository: ProfileRepository = request.app.state.profile_repository
    await profile_repository.upsert_settings(
        claims.sub,
        is_public=body.is_public,
        show_library=body.show_library,
        show_collections=body.show_collections,
        show_trophies=body.show_trophies,
        show_identity=body.show_identity,
    )
    return ProfileSettingsResponse(
        is_public=body.is_public,
        show_library=body.show_library,
        show_collections=body.show_collections,
        show_trophies=body.show_trophies,
        show_identity=body.show_identity,
    )


@router.get(PROFILE_LINK_SITES_PATH, responses=BEARER_ERROR_RESPONSES)
async def list_profile_link_sites(
    request: Request, claims: Annotated[TokenClaims, Depends(require_bearer)]
) -> list[ProfileLinkSiteResponse]:
    """Return every site a profile link may point at, in display order.

    An allowlist rather than free-form URLs: see ``db/migrations/0042_user_profile_links.sql`` for why.
    """
    repository: ProfileLinkRepository = request.app.state.profile_link_repository
    sites = await repository.list_sites()
    return [ProfileLinkSiteResponse(site_key=site.site_key, display_name=site.display_name) for site in sites]


@router.get(PROFILE_LINKS_PATH, responses=BEARER_ERROR_RESPONSES)
async def get_my_profile_links(
    request: Request, claims: Annotated[TokenClaims, Depends(require_bearer)]
) -> list[ProfileLinkResponse]:
    """Return the caller's own declared profile links. Always answerable; never 404s."""
    repository: ProfileLinkRepository = request.app.state.profile_link_repository
    return [_link_response(link) for link in await repository.list_for_user(claims.sub)]


@router.put(PROFILE_LINK_PATH, responses=BAD_REQUEST_RESPONSES)
async def set_my_profile_link(
    site_key: str, body: ProfileLinkRequest, request: Request, claims: Annotated[TokenClaims, Depends(require_bearer)]
) -> ProfileLinkResponse:
    """Declare (or replace) the caller's handle on one allowlisted site.

    :raises fastapi.HTTPException: 400, if ``site_key`` is not allowlisted or ``handle`` is not a valid
        handle. Both are checked here so the caller gets a clean error rather than a foreign-key or CHECK
        violation surfacing as a 500.
    """
    repository: ProfileLinkRepository = request.app.state.profile_link_repository

    sites = {site.site_key: site for site in await repository.list_sites()}
    if site_key not in sites:
        raise HTTPException(status_code=HTTPStatus.BAD_REQUEST, detail=UNKNOWN_SITE_DETAIL)

    handle = body.handle.strip()
    if not _HANDLE_PATTERN.fullmatch(handle):
        raise HTTPException(status_code=HTTPStatus.BAD_REQUEST, detail=INVALID_HANDLE_DETAIL)

    await repository.upsert_link(claims.sub, site_key, handle)
    site = sites[site_key]
    return ProfileLinkResponse(
        site_key=site.site_key,
        display_name=site.display_name,
        handle=handle,
        url=profile_link_url(site.url_template, handle),
    )


@router.delete(PROFILE_LINK_PATH, status_code=HTTPStatus.NO_CONTENT, responses=BEARER_ERROR_RESPONSES)
async def delete_my_profile_link(
    site_key: str, request: Request, claims: Annotated[TokenClaims, Depends(require_bearer)]
) -> Response:
    """Remove the caller's link for one site. Idempotent -- always 204."""
    repository: ProfileLinkRepository = request.app.state.profile_link_repository
    await repository.delete_link(claims.sub, site_key)
    return Response(status_code=HTTPStatus.NO_CONTENT)


@router.get(USER_PROFILE_PATH, responses=NOT_FOUND_RESPONSES)
async def get_user_profile(
    sub: str, request: Request, claims: Annotated[TokenClaims, Depends(require_bearer)]
) -> PublicProfileResponse:
    """Return ``sub``'s public profile, as seen by the caller.

    Follow status/counts are never gated by ``is_public``. A non-owner viewing
    a private profile still gets ``200`` -- with ``psn_account_id=None``, ``library_visible=False``,
    ``collections_visible=False``, ``trophies=None``, ``identity=None``, ``library_count=None`` and
    ``collections_count=None`` -- rather than a 403 or 404, since the follow graph and counts are always
    real and visible regardless.

    ``library_count``/``collections_count`` are gated on the same ``library_visible``/``collections_visible``
    booleans as the links they label, so a count and its link flip together by construction rather than
    through a second gate somebody has to remember. ``collections_count`` additionally counts only
    publicly-listed definitions for a non-owner, matching what ``GET /users/{sub}/collections`` lists --
    an unfiltered count would leak how many private/unlisted collections exist *and* contradict the list.

    :raises fastapi.HTTPException: 404, if ``sub`` has no ``app_users`` row at all.
    """
    repository: Repository = request.app.state.repository
    created_at = await repository.get_created_at(sub)
    if created_at is None:
        raise HTTPException(status_code=HTTPStatus.NOT_FOUND, detail=_USER_NOT_FOUND_DETAIL)

    profile_repository: ProfileRepository = request.app.state.profile_repository
    follow_repository: FollowRepository = request.app.state.follow_repository

    target_settings = await profile_repository.get_settings(sub)
    target_link = await repository.get_link(sub)
    viewer_is_owner = claims.sub == sub
    viewer_can_see_public_sections = viewer_is_owner or target_settings.is_public

    follower_count = await follow_repository.follower_count(sub)
    following_count = await follow_repository.following_count(sub)
    viewer_is_following = await follow_repository.is_following(claims.sub, sub)

    psn_account_id = target_link.psn_account_id if viewer_can_see_public_sections and target_link is not None else None
    library_visible = viewer_is_owner or (target_settings.is_public and target_settings.show_library)
    collections_visible = viewer_is_owner or (target_settings.is_public and target_settings.show_collections)

    trophies = await _cross_user_trophies(request, claims, target_settings, target_link, viewer_can_see_public_sections)
    identity = await _cross_user_identity(request, claims, target_settings, target_link, viewer_can_see_public_sections)

    library_repository: LibraryRepository = request.app.state.library_repository
    collections_repository: CollectionsRepository = request.app.state.collections_repository

    link_repository: ProfileLinkRepository = request.app.state.profile_link_repository
    profile_links = (
        [_link_response(link) for link in await link_repository.list_for_user(sub)]
        if viewer_can_see_public_sections
        else []
    )

    library_count = await library_repository.count_entries(sub) if library_visible else None
    collections_count = (
        await collections_repository.count_definitions(sub, public_only=not viewer_is_owner)
        if collections_visible
        else None
    )

    return PublicProfileResponse(
        sub=sub,
        psn_account_id=psn_account_id,
        is_public=target_settings.is_public,
        viewer_is_owner=viewer_is_owner,
        viewer_is_following=viewer_is_following,
        follower_count=follower_count,
        following_count=following_count,
        library_visible=library_visible,
        collections_visible=collections_visible,
        trophies=trophies,
        identity=identity,
        created_at=created_at.isoformat(),
        library_count=library_count,
        collections_count=collections_count,
        trophies_hidden_by_owner_setting=_trophies_hidden_by_owner_setting(
            viewer_is_owner, target_settings, target_link, trophies
        ),
        profile_links=profile_links,
    )


def _trophies_hidden_by_owner_setting(
    viewer_is_owner: bool,
    target_settings: ProfileSettings,
    target_link: LinkRecord | None,
    trophies: ProfileTrophySummaryResponse | None,
) -> bool:
    if not viewer_is_owner or trophies is not None:
        return False
    if target_link is None or target_link.psn_account_id is None:
        return False
    return not (target_settings.show_trophies and target_link.harvest_trophies)


async def _cross_user_trophies(
    request: Request,
    claims: TokenClaims,
    target_settings: ProfileSettings,
    target_link: LinkRecord | None,
    viewer_can_see_public_sections: bool,
) -> ProfileTrophySummaryResponse | None:
    if not (
        viewer_can_see_public_sections
        and target_settings.show_trophies
        and target_link is not None
        and target_link.harvest_trophies
        and target_link.psn_account_id is not None
    ):
        return None

    trophy_client_factory: TrophyClientFactory = request.app.state.trophy_client_factory
    async with recorded(request_recorder(request), claims.sub, ACTION_PROFILE_LOOKUP, _TROPHIES_LOOKUP) as entry:
        try:
            viewer_client = await trophy_client_factory(claims.sub)
            summary = await viewer_client.trophy_summary(account_id=target_link.psn_account_id)
        except (RuntimeError, PsnAuthError) as exc:
            entry.outcome = OUTCOME_FAILED
            entry.detail = f"{_TROPHIES_LOOKUP} {type(exc).__name__}"
            return None
    return ProfileTrophySummaryResponse(level=summary.level, tier=summary.tier, earned=_counts_response(summary.earned))


async def _cross_user_identity(
    request: Request,
    claims: TokenClaims,
    target_settings: ProfileSettings,
    target_link: LinkRecord | None,
    viewer_can_see_public_sections: bool,
) -> ProfileIdentityResponse | None:
    if not (
        viewer_can_see_public_sections
        and target_settings.show_identity
        and target_link is not None
        and target_link.harvest_identity
        and target_link.psn_account_id is not None
    ):
        return None

    social_client_factory: SocialClientFactory = request.app.state.social_client_factory
    async with recorded(request_recorder(request), claims.sub, ACTION_PROFILE_LOOKUP, _IDENTITY_LOOKUP) as entry:
        try:
            viewer_client = await social_client_factory(claims.sub)
            online_id = await viewer_client.online_id(target_link.psn_account_id)
        except (RuntimeError, PsnAuthError) as exc:
            entry.outcome = OUTCOME_FAILED
            entry.detail = f"{_IDENTITY_LOOKUP} {type(exc).__name__}"
            return None
    if online_id is None:
        return None
    return ProfileIdentityResponse(online_id=online_id)


@router.post(USER_FOLLOW_PATH, status_code=HTTPStatus.NO_CONTENT, responses=BAD_REQUEST_OR_NOT_FOUND_RESPONSES)
async def follow_user(sub: str, request: Request, claims: Annotated[TokenClaims, Depends(require_bearer)]) -> Response:
    """Follow ``sub``.

    Idempotent -- following a user already followed still returns 204. Every call (including a repeat) is
    logged as ``ACTION_FOLLOWED``, matching ``ACTION_TROPHY_FETCH``'s per-request logging precedent.

    :raises fastapi.HTTPException: 404, if ``sub`` has no ``app_users`` row; 400, if ``sub == claims.sub``
        (checked here, before the ``follows_no_self_follow`` CHECK constraint would raise undisguised, for
        a clean error message).
    """
    repository: Repository = request.app.state.repository
    if not await repository.user_exists(sub):
        raise HTTPException(status_code=HTTPStatus.NOT_FOUND, detail=_USER_NOT_FOUND_DETAIL)
    if sub == claims.sub:
        raise HTTPException(status_code=HTTPStatus.BAD_REQUEST, detail=SELF_FOLLOW_DETAIL)

    follow_repository: FollowRepository = request.app.state.follow_repository
    async with recorded(request_recorder(request), claims.sub, ACTION_FOLLOWED, sub):
        await follow_repository.follow(claims.sub, sub)
    return Response(status_code=HTTPStatus.NO_CONTENT)


@router.delete(USER_FOLLOW_PATH, status_code=HTTPStatus.NO_CONTENT, responses=BEARER_ERROR_RESPONSES)
async def unfollow_user(
    sub: str, request: Request, claims: Annotated[TokenClaims, Depends(require_bearer)]
) -> Response:
    """Unfollow ``sub``.

    Idempotent -- always returns 204, even if ``sub`` wasn't followed (or doesn't exist). ``ACTION_UNFOLLOWED``
    is only logged when a row was actually removed, to avoid audit noise on repeat no-op unfollows.
    """
    follow_repository: FollowRepository = request.app.state.follow_repository
    removed = await follow_repository.unfollow(claims.sub, sub)
    if removed:
        audit_repository: AccountActionLogRepository = request.app.state.audit_repository
        await audit_repository.log(claims.sub, ACTION_UNFOLLOWED, sub)
    return Response(status_code=HTTPStatus.NO_CONTENT)


@router.get(USER_FOLLOWERS_PATH, responses=NOT_FOUND_RESPONSES)
async def get_followers(
    sub: str,
    request: Request,
    claims: Annotated[TokenClaims, Depends(require_bearer)],
    limit: Annotated[int, Query(ge=1, le=MAX_FOLLOWS_LIMIT)] = DEFAULT_FOLLOWS_LIMIT,
    offset: Annotated[int, Query(ge=NO_OFFSET)] = NO_OFFSET,
) -> FollowListResponse:
    """List the users following ``sub``, newest first. Not gated by ``is_public``.

    :raises fastapi.HTTPException: 404, if ``sub`` has no ``app_users`` row.
    """
    repository: Repository = request.app.state.repository
    if not await repository.user_exists(sub):
        raise HTTPException(status_code=HTTPStatus.NOT_FOUND, detail=_USER_NOT_FOUND_DETAIL)

    follow_repository: FollowRepository = request.app.state.follow_repository
    edges = await follow_repository.list_followers(sub, limit=limit, offset=offset)
    total = await follow_repository.follower_count(sub)
    entries = [await _follow_entry(request, edge) for edge in edges]
    return FollowListResponse(entries=entries, total=total)


@router.get(USER_FOLLOWING_PATH, responses=NOT_FOUND_RESPONSES)
async def get_following(
    sub: str,
    request: Request,
    claims: Annotated[TokenClaims, Depends(require_bearer)],
    limit: Annotated[int, Query(ge=1, le=MAX_FOLLOWS_LIMIT)] = DEFAULT_FOLLOWS_LIMIT,
    offset: Annotated[int, Query(ge=NO_OFFSET)] = NO_OFFSET,
) -> FollowListResponse:
    """List the users ``sub`` follows, newest first. Not gated by ``is_public``.

    :raises fastapi.HTTPException: 404, if ``sub`` has no ``app_users`` row.
    """
    repository: Repository = request.app.state.repository
    if not await repository.user_exists(sub):
        raise HTTPException(status_code=HTTPStatus.NOT_FOUND, detail=_USER_NOT_FOUND_DETAIL)

    follow_repository: FollowRepository = request.app.state.follow_repository
    edges = await follow_repository.list_following(sub, limit=limit, offset=offset)
    total = await follow_repository.following_count(sub)
    entries = [await _follow_entry(request, edge) for edge in edges]
    return FollowListResponse(entries=entries, total=total)


async def _follow_entry(request: Request, edge: FollowEdge) -> FollowListEntryResponse:
    profile_repository: ProfileRepository = request.app.state.profile_repository
    repository: Repository = request.app.state.repository

    psn_account_id: str | None = None
    settings = await profile_repository.get_settings(edge.sub)
    if settings.is_public:
        link = await repository.get_link(edge.sub)
        if link is not None:
            psn_account_id = link.psn_account_id

    return FollowListEntryResponse(
        sub=edge.sub, psn_account_id=psn_account_id, followed_at=edge.followed_at.isoformat()
    )


@router.get(USER_LIBRARY_GENRES_PATH, responses=NOT_FOUND_RESPONSES)
async def get_user_library_genres(
    sub: str, request: Request, claims: Annotated[TokenClaims, Depends(require_bearer)]
) -> LibraryGenresResponse:
    """Return the distinct, sorted set of genres in ``sub``'s library, read-only -- backs the
    viewer-mode library page's genre filter dropdown.

    :raises fastapi.HTTPException: 404, if ``sub`` has no ``app_users`` row. 403, unless the caller is the
        owner or the target's profile is both public and ``show_library``.
    """
    await _require_visible_section(request, sub, claims, _library_shown)

    library_repository: LibraryRepository = request.app.state.library_repository
    genres = await library_repository.list_genres(sub)
    return LibraryGenresResponse(genres=genres)


@router.get(USER_LIBRARY_PATH, responses=NOT_FOUND_RESPONSES)
async def get_user_library(
    sub: str,
    request: Request,
    claims: Annotated[TokenClaims, Depends(require_bearer)],
    q: Annotated[str | None, Query()] = None,
    genre: Annotated[str | None, Query()] = None,
    sort: Annotated[LibrarySortField, Query()] = LibrarySortField.TITLE,
    sort_dir: Annotated[SortDirection, Query(alias=SORT_DIR_PARAM)] = SortDirection.ASC,
    limit: Annotated[int, Query(ge=1, le=MAX_LIBRARY_LIMIT)] = DEFAULT_LIBRARY_LIMIT,
    offset: Annotated[int, Query(ge=NO_OFFSET)] = NO_OFFSET,
) -> ProfileLibraryPageResponse:
    """Return one page of ``sub``'s library, read-only -- same search/filter/sort/paging support as
    the caller's-own ``GET /library``.

    :raises fastapi.HTTPException: 404, if ``sub`` has no ``app_users`` row. 403, unless the caller is the
        owner or the target's profile is both public and ``show_library``.
    """
    await _require_visible_section(request, sub, claims, _library_shown)

    library_repository: LibraryRepository = request.app.state.library_repository
    games, total = await library_repository.list_entries_with_enrichment(
        sub, search=q, genre=genre, sort=sort, sort_dir=sort_dir, limit=limit, offset=offset
    )
    return ProfileLibraryPageResponse(
        games=[
            ProfileLibraryGameResponse(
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
                percent_completed=None,
                cover_image_url=game.cover_image_url,
                platforms=list(game.platforms),
            )
            for game in games
        ],
        total=total,
    )


@router.get(USER_COLLECTIONS_PATH, responses=NOT_FOUND_RESPONSES)
async def get_user_collections(
    sub: str, request: Request, claims: Annotated[TokenClaims, Depends(require_bearer)]
) -> list[ProfileDefinitionResponse]:
    """Return ``sub``'s saved collection definitions, read-only.

    A non-owner viewer only ever sees ``visibility == "public"`` collections here (0019) -- this is a
    *second*, per-collection gate underneath the account-wide ``show_collections``/``is_public`` one
    ``_require_visible_section`` already enforces; a collection marked ``"private"`` or ``"unlisted"``
    must never appear in this list for anyone but its owner, share link or not. The owner viewing their
    own profile still sees everything, matching every other section's owner-always-sees-own-data rule.

    :raises fastapi.HTTPException: 404, if ``sub`` has no ``app_users`` row. 403, unless the caller is the
        owner or the target's profile is both public and ``show_collections``.
    """
    await _require_visible_section(request, sub, claims, _collections_shown)

    collections_repository: CollectionsRepository = request.app.state.collections_repository
    definitions = await collections_repository.list_definitions(sub)
    viewer_is_owner = claims.sub == sub
    return [
        ProfileDefinitionResponse(
            definition_id=definition.definition_id,
            name=definition.name,
            kind=definition.kind,
            console_id=definition.console_id,
            item_count=definition.item_count,
        )
        for definition in definitions
        if viewer_is_owner or definition.visibility == VISIBILITY_PUBLIC
    ]


def _library_shown(settings: ProfileSettings) -> bool:
    return settings.show_library


def _collections_shown(settings: ProfileSettings) -> bool:
    return settings.show_collections


async def _require_visible_section(
    request: Request, sub: str, claims: TokenClaims, shown: Callable[[ProfileSettings], bool]
) -> None:
    repository: Repository = request.app.state.repository
    if not await repository.user_exists(sub):
        raise HTTPException(status_code=HTTPStatus.NOT_FOUND, detail=_USER_NOT_FOUND_DETAIL)

    if sub == claims.sub:
        return

    profile_repository: ProfileRepository = request.app.state.profile_repository
    settings = await profile_repository.get_settings(sub)
    if not (settings.is_public and shown(settings)):
        raise HTTPException(status_code=HTTPStatus.FORBIDDEN, detail=SECTION_NOT_PUBLIC_DETAIL)


def _link_response(link: ProfileLink) -> ProfileLinkResponse:
    return ProfileLinkResponse(site_key=link.site_key, display_name=link.display_name, handle=link.handle, url=link.url)


def _counts_response(counts: TrophyCounts) -> TrophyCountsResponse:
    return TrophyCountsResponse(bronze=counts.bronze, silver=counts.silver, gold=counts.gold, platinum=counts.platinum)


def _settings_response(settings: ProfileSettings) -> ProfileSettingsResponse:
    return ProfileSettingsResponse(
        is_public=settings.is_public,
        show_library=settings.show_library,
        show_collections=settings.show_collections,
        show_trophies=settings.show_trophies,
        show_identity=settings.show_identity,
    )
