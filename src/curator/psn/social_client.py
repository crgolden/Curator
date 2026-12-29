from __future__ import annotations

from collections.abc import Callable, Coroutine
from enum import StrEnum
from typing import Any, Final

from curator.psn import _identity
from curator.psn._graphql import DATA_KEY, run_persisted_query
from curator.psn._identity import (
    ACCOUNT_ID_KEY,
    MY_ACCOUNT_URL,
    ONLINE_ID_KEY,
    PROFILE_KEY,
    PROFILE_URI,
    SELF_PATH_ID,
    legacy_profile_url,
)
from curator.psn._media import cover_image_url
from curator.psn._product_node import (
    BASE_PRICE_KEY,
    CLASSIFICATION_KEY,
    DEFAULT_PRODUCT_KEY,
    DISCOUNTED_PRICE_KEY,
    ID_KEY,
    INVARIANT_NAME_KEY,
    IS_FREE_KEY,
    MEDIA_KEY,
    NAME_KEY,
    PLATFORMS_KEY,
    PRICE_KEY,
    TYPENAME_KEY,
)
from curator.psn.models import (
    AccountDevice,
    Friendship,
    GameSearchResult,
    PlayerSearchResult,
    Profile,
    ProfileShareLink,
    SocialUser,
)
from curator.psn.session import PsnSession
from curator.psn.store_client import DEFAULT_LOCALE

GAMING_LOUNGE_URI: Final = "https://m.np.playstation.com/api/gamingLoungeGroups/v1"
CPSS_URI: Final = "https://m.np.playstation.com/api/cpss"

MAX_CHAT_GROUPS: Final = 200
MAX_FRIENDS: Final = 1000
DEFAULT_SEARCH_LIMIT: Final = 20
MAX_PLAYER_PAGE_SIZE: Final = 20

FRIENDS_KEY: Final = "friends"
BLOCK_LIST_KEY: Final = "blockList"
SETTINGS_KEY: Final = "settings"
RECEIVED_REQUESTS_KEY: Final = "receivedRequests"
FRIEND_RELATION_KEY: Final = "friendRelation"
PERSONAL_DETAIL_SHARING_KEY: Final = "personalDetailSharing"
FRIENDS_COUNT_KEY: Final = "friendsCount"
MUTUAL_FRIENDS_COUNT_KEY: Final = "mutualFriendsCount"
GROUPS_KEY: Final = "groups"
GROUP_ID_KEY: Final = "groupId"
LIMIT_PARAM: Final = "limit"
OFFSET_PARAM: Final = "offset"
PLATFORM_PARAM: Final = "platform"
GROUP_MEMBERS_FIELD: Final = "members"

ABOUT_ME_KEY: Final = "aboutMe"
AVATAR_URLS_KEY: Final = "avatarUrls"
AVATAR_URL_KEY: Final = "avatarUrl"
LANGUAGES_USED_KEY: Final = "languagesUsed"
IS_OFFICIALLY_VERIFIED_KEY: Final = "isOfficiallyVerified"
LEGACY_PROFILE_FIELDS: Final = (
    "npId,onlineId,accountId,avatarUrls,plus,aboutMe,languagesUsed,"
    "isOfficiallyVerified,personalDetail(@default,profilePictureUrls),"
    "personalDetailSharing"
)

ACCOUNT_DEVICES_KEY: Final = "accountDevices"
DEVICE_ID_KEY: Final = "deviceId"
DEVICE_TYPE_KEY: Final = "deviceType"
DEVICE_NAME_KEY: Final = "deviceName"
ACTIVATION_TYPE_KEY: Final = "activationType"
ACTIVATION_DATE_KEY: Final = "activationDate"
DEACTIVATION_DATE_KEY: Final = "deactivationDate"
INCLUDE_FIELDS_PARAM: Final = "includeFields"
DEVICE_FIELDS: Final = "device,systemData"
DEVICE_PLATFORMS: Final = "PS5,PS4,PS3,PSVita"

SHARE_URL_KEY: Final = "shareUrl"
SHARE_IMAGE_URL_KEY: Final = "shareImageUrl"
SHARE_IMAGE_URL_DESTINATION_KEY: Final = "shareImageUrlDestination"

UNIVERSAL_CONTEXT_SEARCH_KEY: Final = "universalContextSearch"
UNIVERSAL_DOMAIN_SEARCH_KEY: Final = "universalDomainSearch"
RESULTS_KEY: Final = "results"
SEARCH_RESULTS_KEY: Final = "searchResults"
NEXT_KEY: Final = "next"
DOMAIN_KEY: Final = "domain"
RESULT_KEY: Final = "result"
IS_PS_PLUS_KEY: Final = "isPsPlus"
RELATIONSHIP_STATE_KEY: Final = "relationshipState"

SEARCH_TERM_VARIABLE: Final = "searchTerm"
SEARCH_CONTEXT_VARIABLE: Final = "searchContext"
SEARCH_DOMAIN_VARIABLE: Final = "searchDomain"
PAGE_SIZE_VARIABLE: Final = "pageSize"
PAGE_OFFSET_VARIABLE: Final = "pageOffset"
NEXT_CURSOR_VARIABLE: Final = "nextCursor"
DISPLAY_TITLE_LOCALE_VARIABLE: Final = "displayTitleLocale"

_SEARCH_COMMON_HEADERS = {
    "accept": "application/json",
    "content-type": "application/json",
    "apollographql-client-name": "PlayStationApp-Android",
    "apollographql-client-version": "25.4.0",
}

CONTEXT_SEARCH_OPERATION: Final = "metGetContextSearchResults"
DOMAIN_SEARCH_OPERATION: Final = "metGetDomainSearchResults"

SOCIAL_CONTEXT_SEARCH_HASH: Final = "ac5fb2b82c4d086ca0d272fba34418ab327a7762dd2cd620e63f175bbc5aff10"
SOCIAL_DOMAIN_SEARCH_HASH: Final = "23ece284bf8bdc50bfa30a4d97fd4d733e723beb7a42dff8c1ee883f8461a2e1"
GAME_CONTEXT_SEARCH_HASH: Final = "a2fbc15433b37ca7bfcd7112f741735e13268f5e9ebd5ffce51b85acc126f41d"
GAME_DOMAIN_SEARCH_HASH: Final = "b51624299bd17b3799f77c9f097cc8887a04d3873f0329095976a841595bc902"

_OP_CONTEXT_SEARCH_SOCIAL = (CONTEXT_SEARCH_OPERATION, SOCIAL_CONTEXT_SEARCH_HASH)
_OP_DOMAIN_SEARCH_SOCIAL = (DOMAIN_SEARCH_OPERATION, SOCIAL_DOMAIN_SEARCH_HASH)
_OP_CONTEXT_SEARCH_GAME = (CONTEXT_SEARCH_OPERATION, GAME_CONTEXT_SEARCH_HASH)
_OP_DOMAIN_SEARCH_GAME = (DOMAIN_SEARCH_OPERATION, GAME_DOMAIN_SEARCH_HASH)

SOCIAL_SEARCH_CONTEXT: Final = "MobileUniversalSearchSocial"
GAME_SEARCH_CONTEXT: Final = "MobileUniversalSearchGame"


class GameSearchDomain(StrEnum):
    FULL_GAMES = "MobileGames"
    ADD_ONS = "MobileAddOns"


PLAYER_SEARCH_DOMAIN: Final = "SocialAllAccounts"

MAX_GAME_SEARCH_PAGES: Final = 3

FRIENDSHIP_TARGET_REQUIRED_MESSAGE: Final = "friendship() requires a target user (online_id or account_id)."
IS_BLOCKED_TARGET_REQUIRED_MESSAGE: Final = "is_blocked() requires a target user (online_id or account_id)."
FRIENDSHIP_SUMMARY_URL: Final = "{friend_url}/summary"
BLOCKS_URL: Final = f"{PROFILE_URI}/{SELF_PATH_ID}/blocks"
AVAILABLE_TO_PLAY_URL: Final = "{friends_url}/subscribing/availableToPlay"
MY_CHAT_GROUPS_URL: Final = f"{GAMING_LOUNGE_URI}/members/{SELF_PATH_ID}/{GROUPS_KEY}"
SHARE_PROFILE_URL: Final = CPSS_URI + "/v1/share/profile/{account_id}"


def friends_url(path_id: str) -> str:
    return f"{PROFILE_URI}/{path_id}/{FRIENDS_KEY}"


def friend_url(account_id: str) -> str:
    return f"{friends_url(SELF_PATH_ID)}/{account_id}"


def friendship_summary_url(account_id: str) -> str:
    return FRIENDSHIP_SUMMARY_URL.format(friend_url=friend_url(account_id))


def blocks_url() -> str:
    return BLOCKS_URL


def available_to_play_url() -> str:
    return AVAILABLE_TO_PLAY_URL.format(friends_url=friends_url(SELF_PATH_ID))


def received_requests_url() -> str:
    return f"{friends_url(SELF_PATH_ID)}/{RECEIVED_REQUESTS_KEY}"


def my_chat_groups_url() -> str:
    return MY_CHAT_GROUPS_URL


def share_profile_url(account_id: str) -> str:
    return SHARE_PROFILE_URL.format(account_id=account_id)


def _profile(data: dict[str, Any]) -> Profile:
    raw_profile = data.get(PROFILE_KEY)
    profile: dict[str, Any] = raw_profile if isinstance(raw_profile, dict) else {}
    avatars = profile.get(AVATAR_URLS_KEY) or []
    return Profile(
        about_me=profile.get(ABOUT_ME_KEY),
        avatars=tuple(
            str(avatar.get(AVATAR_URL_KEY))
            for avatar in avatars
            if isinstance(avatar, dict) and avatar.get(AVATAR_URL_KEY)
        ),
        languages=tuple(profile.get(LANGUAGES_USED_KEY) or ()),
        is_officially_verified=bool(profile.get(IS_OFFICIALLY_VERIFIED_KEY, False)),
        personal_detail=None,
    )


def _player_search_result(item: dict[str, Any]) -> PlayerSearchResult:
    player = item.get(RESULT_KEY) or {}
    return PlayerSearchResult(
        account_id=player.get(ACCOUNT_ID_KEY),
        online_id=player.get(ONLINE_ID_KEY),
        avatar_url=player.get(AVATAR_URL_KEY),
        is_ps_plus=player.get(IS_PS_PLUS_KEY),
        relationship=player.get(RELATIONSHIP_STATE_KEY),
    )


def _game_search_result(item: dict[str, Any]) -> GameSearchResult:
    result = item.get(RESULT_KEY) or {}
    price = result.get(PRICE_KEY) or {}
    default_product = result.get(DEFAULT_PRODUCT_KEY) or {}
    return GameSearchResult(
        id=result.get(ID_KEY),
        kind=result.get(TYPENAME_KEY),
        default_product_id=default_product.get(ID_KEY),
        name=result.get(NAME_KEY) or result.get(INVARIANT_NAME_KEY),
        platforms=tuple(str(platform) for platform in (result.get(PLATFORMS_KEY) or ())),
        cover_image_url=cover_image_url(result.get(MEDIA_KEY)),
        classification=result.get(CLASSIFICATION_KEY),
        price=price.get(BASE_PRICE_KEY),
        discounted_price=price.get(DISCOUNTED_PRICE_KEY),
        is_free=price.get(IS_FREE_KEY),
    )


def _domain_container(results_by_domain: list[Any], domain: GameSearchDomain) -> dict[str, Any]:
    for entry in results_by_domain:
        if isinstance(entry, dict) and entry.get(DOMAIN_KEY) == domain:
            return entry
    return {}


def _context_results(response: dict[str, Any]) -> list[Any]:
    return list(((response.get(DATA_KEY) or {}).get(UNIVERSAL_CONTEXT_SEARCH_KEY) or {}).get(RESULTS_KEY) or [])


def _domain_page(response: dict[str, Any]) -> dict[str, Any]:
    page: dict[str, Any] = (response.get(DATA_KEY) or {}).get(UNIVERSAL_DOMAIN_SEARCH_KEY) or {}
    return page


class SocialClient:
    def __init__(self, session: PsnSession) -> None:
        self._session = session

    async def friends(
        self,
        online_id: str | None = None,
        account_id: str | None = None,
        limit: int = MAX_FRIENDS,
    ) -> list[SocialUser]:
        return await self._session.run_with_reauth(lambda: self._friends(online_id, account_id, limit))

    async def _friends(self, online_id: str | None, account_id: str | None, limit: int) -> list[SocialUser]:
        path_id = await _identity.path_account_id(self._session, online_id, account_id)
        response = (await self._session.get(friends_url(path_id), params={LIMIT_PARAM: min(MAX_FRIENDS, limit)})).json()
        friend_ids = response.get(FRIENDS_KEY) or []
        return [
            SocialUser(account_id=fid, online_id=await _identity.online_id_for(self._session, fid))
            for fid in friend_ids
        ]

    async def blocked(self) -> list[SocialUser]:
        return await self._session.run_with_reauth(self._blocked)

    async def _blocked(self) -> list[SocialUser]:
        response = (await self._session.get(blocks_url())).json()
        block_ids = response.get(BLOCK_LIST_KEY) or []
        return [
            SocialUser(account_id=bid, online_id=await _identity.online_id_for(self._session, bid)) for bid in block_ids
        ]

    async def available_to_play(self) -> list[SocialUser]:
        return await self._session.run_with_reauth(self._available_to_play)

    async def _available_to_play(self) -> list[SocialUser]:
        response = (await self._session.get(available_to_play_url())).json()
        entries = response.get(SETTINGS_KEY) or []
        return [
            SocialUser(
                account_id=entry[ACCOUNT_ID_KEY],
                online_id=await _identity.online_id_for(self._session, entry[ACCOUNT_ID_KEY]),
            )
            for entry in entries
        ]

    async def friend_requests(self) -> list[SocialUser]:
        return await self._session.run_with_reauth(self._friend_requests)

    async def _friend_requests(self) -> list[SocialUser]:
        response = (await self._session.get(received_requests_url())).json()
        requests = response.get(RECEIVED_REQUESTS_KEY) or []
        return [
            SocialUser(
                account_id=entry[ACCOUNT_ID_KEY],
                online_id=await _identity.online_id_for(self._session, entry[ACCOUNT_ID_KEY]),
            )
            for entry in requests
        ]

    async def friendship(self, online_id: str | None = None, account_id: str | None = None) -> Friendship:
        if online_id is None and account_id is None:
            raise ValueError(FRIENDSHIP_TARGET_REQUIRED_MESSAGE)
        return await self._session.run_with_reauth(lambda: self._friendship(online_id, account_id))

    async def _friendship(self, online_id: str | None, account_id: str | None) -> Friendship:
        target_account_id = await _identity.account_id_for(self._session, online_id, account_id)
        data = (await self._session.get(friendship_summary_url(target_account_id))).json()
        return Friendship(
            relation=data.get(FRIEND_RELATION_KEY),
            personal_detail_sharing=data.get(PERSONAL_DETAIL_SHARING_KEY),
            friends_count=data.get(FRIENDS_COUNT_KEY),
            mutual_friends_count=data.get(MUTUAL_FRIENDS_COUNT_KEY),
        )

    async def chat_group_ids(self) -> list[str]:
        return await self._session.run_with_reauth(self._chat_group_ids)

    async def _chat_group_ids(self) -> list[str]:
        response = (
            await self._session.get(
                my_chat_groups_url(),
                params={INCLUDE_FIELDS_PARAM: GROUP_MEMBERS_FIELD, LIMIT_PARAM: MAX_CHAT_GROUPS, OFFSET_PARAM: 0},
            )
        ).json()
        return [str(group[GROUP_ID_KEY]) for group in (response.get(GROUPS_KEY) or []) if group.get(GROUP_ID_KEY)]

    async def profile(self, online_id: str | None = None, account_id: str | None = None) -> Profile:
        return await self._session.run_with_reauth(lambda: self._profile(online_id, account_id))

    async def _profile(self, online_id: str | None, account_id: str | None) -> Profile:
        resolved_online_id = await _identity.target_online_id(self._session, online_id, account_id)
        data = (
            await self._session.get(
                legacy_profile_url(resolved_online_id),
                params={
                    _identity.FIELDS_PARAM: LEGACY_PROFILE_FIELDS,
                },
            )
        ).json()
        return _profile(data)

    async def is_blocked(self, online_id: str | None = None, account_id: str | None = None) -> bool:
        if online_id is None and account_id is None:
            raise ValueError(IS_BLOCKED_TARGET_REQUIRED_MESSAGE)
        return await self._session.run_with_reauth(lambda: self._is_blocked(online_id, account_id))

    async def _is_blocked(self, online_id: str | None, account_id: str | None) -> bool:
        target_account_id = await _identity.account_id_for(self._session, online_id, account_id)
        response = (await self._session.get(blocks_url())).json()
        return target_account_id in (response.get(BLOCK_LIST_KEY) or [])

    async def universal_search_players(self, query: str, limit: int = DEFAULT_SEARCH_LIMIT) -> list[PlayerSearchResult]:
        return await self._session.run_with_reauth(lambda: self._universal_search_players(query, limit))

    async def _universal_search_players(self, query: str, limit: int) -> list[PlayerSearchResult]:
        response = await run_persisted_query(
            self._session,
            _OP_CONTEXT_SEARCH_SOCIAL,
            {
                SEARCH_TERM_VARIABLE: query,
                SEARCH_CONTEXT_VARIABLE: SOCIAL_SEARCH_CONTEXT,
                DISPLAY_TITLE_LOCALE_VARIABLE: DEFAULT_LOCALE,
            },
            headers=_SEARCH_COMMON_HEADERS,
            check_errors=False,
        )
        results_by_domain = _context_results(response)
        container = results_by_domain[0] if results_by_domain else {}
        items = list(container.get(SEARCH_RESULTS_KEY) or [])
        next_cursor = container.get(NEXT_KEY)

        while len(items) < limit and next_cursor:
            response = await run_persisted_query(
                self._session,
                _OP_DOMAIN_SEARCH_SOCIAL,
                {
                    SEARCH_TERM_VARIABLE: query,
                    SEARCH_DOMAIN_VARIABLE: PLAYER_SEARCH_DOMAIN,
                    DISPLAY_TITLE_LOCALE_VARIABLE: DEFAULT_LOCALE,
                    PAGE_SIZE_VARIABLE: min(MAX_PLAYER_PAGE_SIZE, limit - len(items)),
                    PAGE_OFFSET_VARIABLE: len(items),
                    NEXT_CURSOR_VARIABLE: next_cursor,
                },
                headers=_SEARCH_COMMON_HEADERS,
                check_errors=False,
            )
            container = _domain_page(response)
            page_items = container.get(SEARCH_RESULTS_KEY) or []
            if not page_items:
                break
            items.extend(page_items)
            next_cursor = container.get(NEXT_KEY)

        return [_player_search_result(item) for item in items[:limit]]

    async def universal_search_games(
        self, query: str, *, domain: GameSearchDomain = GameSearchDomain.FULL_GAMES, limit: int = DEFAULT_SEARCH_LIMIT
    ) -> list[GameSearchResult]:
        return await self._session.run_with_reauth(lambda: self._universal_search_games(query, domain, limit))

    async def _universal_search_games(self, query: str, domain: GameSearchDomain, limit: int) -> list[GameSearchResult]:
        response = await run_persisted_query(
            self._session,
            _OP_CONTEXT_SEARCH_GAME,
            {
                SEARCH_TERM_VARIABLE: query,
                SEARCH_CONTEXT_VARIABLE: GAME_SEARCH_CONTEXT,
                DISPLAY_TITLE_LOCALE_VARIABLE: DEFAULT_LOCALE,
            },
            headers=_SEARCH_COMMON_HEADERS,
            check_errors=False,
        )
        container = _domain_container(_context_results(response), domain)
        items = list(container.get(SEARCH_RESULTS_KEY) or [])
        next_cursor = container.get(NEXT_KEY)

        for _page in range(MAX_GAME_SEARCH_PAGES):
            if len(items) >= limit or not next_cursor:
                break
            response = await run_persisted_query(
                self._session,
                _OP_DOMAIN_SEARCH_GAME,
                {
                    SEARCH_TERM_VARIABLE: query,
                    SEARCH_DOMAIN_VARIABLE: domain,
                    PAGE_SIZE_VARIABLE: limit - len(items),
                    PAGE_OFFSET_VARIABLE: len(items),
                    NEXT_CURSOR_VARIABLE: next_cursor,
                },
                headers=_SEARCH_COMMON_HEADERS,
                check_errors=False,
            )
            container = _domain_page(response)
            page_items = container.get(SEARCH_RESULTS_KEY) or []
            if not page_items:
                break
            items.extend(page_items)
            next_cursor = container.get(NEXT_KEY)

        return [_game_search_result(item) for item in items[:limit]]

    async def devices(self) -> list[AccountDevice]:
        return await self._session.run_with_reauth(self._devices)

    async def _devices(self) -> list[AccountDevice]:
        response = (
            await self._session.get(
                MY_ACCOUNT_URL,
                params={INCLUDE_FIELDS_PARAM: DEVICE_FIELDS, PLATFORM_PARAM: DEVICE_PLATFORMS},
            )
        ).json()
        devices: list[AccountDevice] = []
        for entry in response.get(ACCOUNT_DEVICES_KEY) or []:
            devices.append(
                AccountDevice(
                    device_id=entry.get(DEVICE_ID_KEY),
                    device_type=entry.get(DEVICE_TYPE_KEY),
                    device_name=entry.get(DEVICE_NAME_KEY),
                    activation_type=entry.get(ACTIVATION_TYPE_KEY),
                    activation_date=entry.get(ACTIVATION_DATE_KEY),
                    deactivation_date=entry.get(DEACTIVATION_DATE_KEY),
                )
            )
        return devices

    async def online_id(self, account_id: str) -> str | None:
        return await self._session.run_with_reauth(lambda: _identity.online_id_for(self._session, account_id))

    async def share_link(self) -> ProfileShareLink:
        return await self._session.run_with_reauth(self._share_link)

    async def _share_link(self) -> ProfileShareLink:
        account_id = await _identity.own_account_id(self._session)
        data = (await self._session.get(share_profile_url(account_id))).json()
        return ProfileShareLink(
            share_url=data.get(SHARE_URL_KEY),
            share_image_url=data.get(SHARE_IMAGE_URL_KEY),
            share_image_url_destination=data.get(SHARE_IMAGE_URL_DESTINATION_KEY),
        )


SocialClientFactory = Callable[[str], Coroutine[Any, Any, SocialClient]]
