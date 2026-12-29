from __future__ import annotations

import re
from collections.abc import Callable, Coroutine
from datetime import timedelta
from typing import TYPE_CHECKING, Any, Final

from curator.psn import _identity
from curator.psn.models import (
    ALL_TROPHY_GROUPS,
    DEFAULT_TITLE_STATS_LIMIT,
    DEFAULT_TROPHY_TITLE_LIMIT,
    TitleStat,
    TrophyDetail,
    TrophyGroup,
    TrophyGroups,
    TrophySummary,
    TrophyTitle,
    trophy_counts,
)
from curator.psn.session import PsnSession
from curator.psn.title_platform import ConsolePlatform

if TYPE_CHECKING:
    from curator.psn.trophy_cache import CachedTrophyClient

TROPHIES_URI: Final = "https://m.np.playstation.com/api/trophy/v1"
GAMES_LIST_URI: Final = "https://m.np.playstation.com/api/gamelist/v2"
USERS_SEGMENT: Final = "users"
TROPHY_SUMMARY_SEGMENT: Final = "trophySummary"
NP_COMMUNICATION_IDS_SEGMENT: Final = "npCommunicationIds"

PS4_GAME_CATEGORY: Final = "ps4_game"
PS5_NATIVE_GAME_CATEGORY: Final = "ps5_native_game"
UNKNOWN_CATEGORY: Final = "UNKNOWN"
MAX_TROPHY_TITLE_PAGES: Final = 10
MAX_TITLE_TROPHY_PAGES: Final = 10
MAX_TITLE_STATS_PAGES: Final = 10

_PLATFORM_CATEGORY_NAMES: Final = {
    PS4_GAME_CATEGORY: ConsolePlatform.PS4,
    PS5_NATIVE_GAME_CATEGORY: ConsolePlatform.PS5,
}

TROPHY_LEVEL_KEY: Final = "trophyLevel"
PROGRESS_KEY: Final = "progress"
TIER_KEY: Final = "tier"
EARNED_TROPHIES_KEY: Final = "earnedTrophies"
DEFINED_TROPHIES_KEY: Final = "definedTrophies"
TROPHY_TITLES_KEY: Final = "trophyTitles"
TROPHY_TITLE_NAME_KEY: Final = "trophyTitleName"
NP_COMMUNICATION_ID_KEY: Final = "npCommunicationId"
TROPHY_TITLE_PLATFORM_KEY: Final = "trophyTitlePlatform"
LAST_UPDATED_KEY: Final = "lastUpdatedDateTime"
NEXT_OFFSET_KEY: Final = "nextOffset"
TITLES_KEY: Final = "titles"
TROPHIES_KEY: Final = "trophies"
TROPHY_ID_KEY: Final = "trophyId"
TROPHY_NAME_KEY: Final = "trophyName"
TROPHY_DETAIL_KEY: Final = "trophyDetail"
TROPHY_TYPE_KEY: Final = "trophyType"
TROPHY_HIDDEN_KEY: Final = "trophyHidden"
TROPHY_ICON_URL_KEY: Final = "trophyIconUrl"
EARNED_KEY: Final = "earned"
EARNED_DATE_KEY: Final = "earnedDateTime"
PROGRESS_RATE_KEY: Final = "progressRate"
TROPHY_EARNED_RATE_KEY: Final = "trophyEarnedRate"
TROPHY_GROUPS_KEY: Final = "trophyGroups"
TROPHY_GROUP_ID_KEY: Final = "trophyGroupId"
TROPHY_GROUP_NAME_KEY: Final = "trophyGroupName"
TROPHY_GROUP_DETAIL_KEY: Final = "trophyGroupDetail"
TROPHY_GROUP_ICON_URL_KEY: Final = "trophyGroupIconUrl"
TITLE_ID_KEY: Final = "titleId"
NAME_KEY: Final = "name"
CATEGORY_KEY: Final = "category"
PLAY_COUNT_KEY: Final = "playCount"
FIRST_PLAYED_KEY: Final = "firstPlayedDateTime"
LAST_PLAYED_KEY: Final = "lastPlayedDateTime"
PLAY_DURATION_KEY: Final = "playDuration"
IMAGE_URL_KEY: Final = "imageUrl"

TROPHY_SERVICE: Final = "trophy"
PS5_TROPHY_SERVICE: Final = "trophy2"
LIST_SEPARATOR: Final = ","

LIMIT_PARAM: Final = "limit"
OFFSET_PARAM: Final = "offset"
SERVICE_NAME_PARAM: Final = "npServiceName"
TITLE_IDS_PARAM: Final = "npTitleIds"
TROPHY_TITLE_PAGE_SIZE: Final = 50
TITLE_TROPHY_PAGE_SIZE: Final = 200
TITLE_STATS_PAGE_SIZE: Final = 200
UNREPORTED: Final = -1

RE_PLAY_DURATION: Final = re.compile(r"PT(?:(\d+)H)?(?:(\d+)M)?(?:(\d+)S)?")


def trophy_summary_url(path_id: str) -> str:
    return f"{TROPHIES_URI}/{USERS_SEGMENT}/{path_id}/{TROPHY_SUMMARY_SEGMENT}"


def trophy_titles_url(path_id: str) -> str:
    return f"{TROPHIES_URI}/{USERS_SEGMENT}/{path_id}/{TROPHY_TITLES_KEY}"


def title_trophy_titles_url(path_id: str) -> str:
    return f"{TROPHIES_URI}/{USERS_SEGMENT}/{path_id}/{TITLES_KEY}/{TROPHY_TITLES_KEY}"


def trophy_groups_url(np_communication_id: str) -> str:
    return f"{TROPHIES_URI}/{NP_COMMUNICATION_IDS_SEGMENT}/{np_communication_id}/{TROPHY_GROUPS_KEY}"


def user_trophy_groups_url(path_id: str, np_communication_id: str) -> str:
    user = f"{TROPHIES_URI}/{USERS_SEGMENT}/{path_id}"
    return f"{user}/{NP_COMMUNICATION_IDS_SEGMENT}/{np_communication_id}/{TROPHY_GROUPS_KEY}"


def group_trophies_url(np_communication_id: str, group: str) -> str:
    return f"{trophy_groups_url(np_communication_id)}/{group}/{TROPHIES_KEY}"


def user_group_trophies_url(path_id: str, np_communication_id: str, group: str) -> str:
    return f"{user_trophy_groups_url(path_id, np_communication_id)}/{group}/{TROPHIES_KEY}"


def title_stats_url(path_id: str) -> str:
    return f"{GAMES_LIST_URI}/{USERS_SEGMENT}/{path_id}/{TITLES_KEY}"


def _trophy_service_name(platform: str) -> str:
    return PS5_TROPHY_SERVICE if platform.upper() == ConsolePlatform.PS5 else TROPHY_SERVICE


def _to_float(value: Any) -> float | None:
    if value is None:
        return None
    try:
        return float(value)
    except TypeError, ValueError:
        return None


def _play_duration_seconds(play_duration: str | None) -> int | None:
    if not play_duration:
        return None
    match = RE_PLAY_DURATION.search(play_duration)
    if not match:
        return None
    hours, minutes, seconds = (int(g) if g else 0 for g in match.groups())
    return int(timedelta(hours=hours, minutes=minutes, seconds=seconds).total_seconds())


def _platforms(value: Any) -> tuple[str, ...]:
    return tuple(platform for platform in value.split(LIST_SEPARATOR) if platform) if value else ()


def _trophy_title(data: dict[str, Any]) -> TrophyTitle:
    return TrophyTitle(
        name=data.get(TROPHY_TITLE_NAME_KEY),
        np_communication_id=data.get(NP_COMMUNICATION_ID_KEY),
        platforms=_platforms(data.get(TROPHY_TITLE_PLATFORM_KEY)),
        progress=data.get(PROGRESS_KEY),
        earned=trophy_counts(data.get(EARNED_TROPHIES_KEY)),
        defined=trophy_counts(data.get(DEFINED_TROPHIES_KEY)),
        last_updated=data.get(LAST_UPDATED_KEY),
    )


class TrophyClient:
    def __init__(self, session: PsnSession) -> None:
        self._session = session

    async def trophy_summary(self, online_id: str | None = None, account_id: str | None = None) -> TrophySummary:
        return await self._session.run_with_reauth(lambda: self._trophy_summary(online_id, account_id))

    async def _trophy_summary(self, online_id: str | None, account_id: str | None) -> TrophySummary:
        if online_id is None and account_id is None:
            path_id = _identity.SELF_PATH_ID
            resolved_account_id = await _identity.own_account_id(self._session)
        else:
            resolved_account_id = await _identity.account_id_for(self._session, online_id, account_id)
            path_id = resolved_account_id
        data = (await self._session.get(trophy_summary_url(path_id))).json()
        return TrophySummary(
            level=data.get(TROPHY_LEVEL_KEY, UNREPORTED),
            progress=data.get(PROGRESS_KEY, UNREPORTED),
            tier=data.get(TIER_KEY, UNREPORTED),
            earned=trophy_counts(data.get(EARNED_TROPHIES_KEY)),
            account_id=resolved_account_id,
        )

    async def trophy_titles(
        self,
        online_id: str | None = None,
        account_id: str | None = None,
        limit: int = DEFAULT_TROPHY_TITLE_LIMIT,
    ) -> list[TrophyTitle]:
        return await self._session.run_with_reauth(lambda: self._trophy_titles(online_id, account_id, limit))

    async def _trophy_titles(self, online_id: str | None, account_id: str | None, limit: int) -> list[TrophyTitle]:
        path_id = await _identity.path_account_id(self._session, online_id, account_id)
        titles: list[TrophyTitle] = []
        offset = 0
        for _page in range(MAX_TROPHY_TITLE_PAGES):
            if len(titles) >= limit:
                break
            page_limit = min(TROPHY_TITLE_PAGE_SIZE, limit - len(titles))
            response = (
                await self._session.get(
                    trophy_titles_url(path_id), params={LIMIT_PARAM: page_limit, OFFSET_PARAM: offset}
                )
            ).json()
            entries = response.get(TROPHY_TITLES_KEY) or []
            if not entries:
                break
            titles.extend(_trophy_title(entry) for entry in entries)
            offset += len(entries)
            if (response.get(NEXT_OFFSET_KEY) or 0) <= 0:
                break
        return titles

    async def trophy_titles_for_title(
        self,
        title_ids: list[str],
        online_id: str | None = None,
        account_id: str | None = None,
    ) -> list[TrophyTitle]:
        return await self._session.run_with_reauth(
            lambda: self._trophy_titles_for_title(title_ids, online_id, account_id)
        )

    async def _trophy_titles_for_title(
        self,
        title_ids: list[str],
        online_id: str | None,
        account_id: str | None,
    ) -> list[TrophyTitle]:
        path_id = await _identity.path_account_id(self._session, online_id, account_id)
        response = (
            await self._session.get(
                title_trophy_titles_url(path_id), params={TITLE_IDS_PARAM: LIST_SEPARATOR.join(title_ids)}
            )
        ).json()
        titles: list[TrophyTitle] = []
        for title in response.get(TITLES_KEY) or []:
            for entry in title.get(TROPHY_TITLES_KEY) or []:
                titles.append(_trophy_title(entry))
        return titles

    async def title_trophies(
        self,
        np_communication_id: str,
        platform: str,
        online_id: str | None = None,
        account_id: str | None = None,
        group: str = ALL_TROPHY_GROUPS,
        limit: int | None = None,
    ) -> list[TrophyDetail]:
        return await self._session.run_with_reauth(
            lambda: self._title_trophies(np_communication_id, platform, online_id, account_id, group, limit)
        )

    async def _title_trophies(
        self,
        np_communication_id: str,
        platform: str,
        online_id: str | None,
        account_id: str | None,
        group: str,
        limit: int | None,
    ) -> list[TrophyDetail]:
        path_id = await _identity.path_account_id(self._session, online_id, account_id)
        service_name = _trophy_service_name(platform)
        meta_url = group_trophies_url(np_communication_id, group)
        progress_url = user_group_trophies_url(path_id, np_communication_id, group)
        details: list[TrophyDetail] = []
        offset = 0
        for _page in range(MAX_TITLE_TROPHY_PAGES):
            if limit is not None and len(details) >= limit:
                break
            page_limit = TITLE_TROPHY_PAGE_SIZE if limit is None else min(TITLE_TROPHY_PAGE_SIZE, limit - len(details))
            params = {SERVICE_NAME_PARAM: service_name, LIMIT_PARAM: page_limit, OFFSET_PARAM: offset}
            meta_response = (await self._session.get(meta_url, params=params)).json()
            progress_response = (await self._session.get(progress_url, params=params)).json()
            trophies = meta_response.get(TROPHIES_KEY) or []
            progresses = progress_response.get(TROPHIES_KEY) or []
            if not trophies:
                break
            for trophy, progress in zip(trophies, progresses, strict=False):
                merged = {**trophy, **progress}
                details.append(
                    TrophyDetail(
                        trophy_id=merged.get(TROPHY_ID_KEY),
                        name=merged.get(TROPHY_NAME_KEY),
                        detail=merged.get(TROPHY_DETAIL_KEY),
                        type=merged.get(TROPHY_TYPE_KEY),
                        hidden=merged.get(TROPHY_HIDDEN_KEY),
                        icon_url=merged.get(TROPHY_ICON_URL_KEY),
                        earned=merged.get(EARNED_KEY),
                        earned_date=merged.get(EARNED_DATE_KEY),
                        progress_rate=merged.get(PROGRESS_RATE_KEY),
                        rarity=_to_float(merged.get(TROPHY_EARNED_RATE_KEY)),
                    )
                )
            offset += len(trophies)
            if (meta_response.get(NEXT_OFFSET_KEY) or 0) <= 0:
                break
        return details

    async def trophy_groups(
        self,
        np_communication_id: str,
        platform: str,
        online_id: str | None = None,
        account_id: str | None = None,
    ) -> TrophyGroups:
        return await self._session.run_with_reauth(
            lambda: self._trophy_groups(np_communication_id, platform, online_id, account_id)
        )

    async def _trophy_groups(
        self,
        np_communication_id: str,
        platform: str,
        online_id: str | None,
        account_id: str | None,
    ) -> TrophyGroups:
        path_id = await _identity.path_account_id(self._session, online_id, account_id)
        params = {SERVICE_NAME_PARAM: _trophy_service_name(platform)}
        meta = (await self._session.get(trophy_groups_url(np_communication_id), params=params)).json()
        progress = (await self._session.get(user_trophy_groups_url(path_id, np_communication_id), params=params)).json()
        merged = {**meta, **progress}
        merged_groups = [
            {**meta_group, **progress_group}
            for meta_group, progress_group in zip(
                meta.get(TROPHY_GROUPS_KEY) or [],
                progress.get(TROPHY_GROUPS_KEY) or [],
                strict=False,
            )
        ]
        groups = tuple(
            TrophyGroup(
                group_id=group.get(TROPHY_GROUP_ID_KEY),
                name=group.get(TROPHY_GROUP_NAME_KEY),
                detail=group.get(TROPHY_GROUP_DETAIL_KEY),
                icon_url=group.get(TROPHY_GROUP_ICON_URL_KEY),
                progress=group.get(PROGRESS_KEY),
                defined=trophy_counts(group.get(DEFINED_TROPHIES_KEY)),
                earned=trophy_counts(group.get(EARNED_TROPHIES_KEY)),
                last_updated=group.get(LAST_UPDATED_KEY),
            )
            for group in merged_groups
        )
        return TrophyGroups(
            title_name=merged.get(TROPHY_TITLE_NAME_KEY),
            platforms=tuple(sorted(_platforms(merged.get(TROPHY_TITLE_PLATFORM_KEY)))),
            progress=merged.get(PROGRESS_KEY),
            defined=trophy_counts(merged.get(DEFINED_TROPHIES_KEY)),
            earned=trophy_counts(merged.get(EARNED_TROPHIES_KEY)),
            groups=groups,
            last_updated=merged.get(LAST_UPDATED_KEY),
        )

    async def title_stats(
        self,
        online_id: str | None = None,
        account_id: str | None = None,
        limit: int = DEFAULT_TITLE_STATS_LIMIT,
    ) -> list[TitleStat]:
        return await self._session.run_with_reauth(lambda: self._title_stats(online_id, account_id, limit))

    async def _title_stats(self, online_id: str | None, account_id: str | None, limit: int) -> list[TitleStat]:
        path_id = await _identity.path_account_id(self._session, online_id, account_id)
        stats: list[TitleStat] = []
        offset = 0
        for _page in range(MAX_TITLE_STATS_PAGES):
            if len(stats) >= limit:
                break
            page_limit = min(TITLE_STATS_PAGE_SIZE, limit - len(stats))
            response = (
                await self._session.get(
                    title_stats_url(path_id), params={LIMIT_PARAM: page_limit, OFFSET_PARAM: offset}
                )
            ).json()
            titles = response.get(TITLES_KEY) or []
            if not titles:
                break
            for title in titles:
                stats.append(
                    TitleStat(
                        title_id=title.get(TITLE_ID_KEY),
                        name=title.get(NAME_KEY),
                        category=_PLATFORM_CATEGORY_NAMES.get(title.get(CATEGORY_KEY), UNKNOWN_CATEGORY),
                        play_count=title.get(PLAY_COUNT_KEY),
                        first_played=title.get(FIRST_PLAYED_KEY),
                        last_played=title.get(LAST_PLAYED_KEY),
                        play_duration_seconds=_play_duration_seconds(title.get(PLAY_DURATION_KEY)),
                        image_url=title.get(IMAGE_URL_KEY),
                    )
                )
            offset += len(titles)
            if (response.get(NEXT_OFFSET_KEY) or 0) <= 0:
                break
        return stats


type TrophyClientFactory = Callable[[str], Coroutine[Any, Any, TrophyClient | CachedTrophyClient]]
