from __future__ import annotations

from typing import TYPE_CHECKING, Any, Final, Protocol

from pydantic import TypeAdapter

from curator.psn.models import (
    ALL_TROPHY_GROUPS,
    DEFAULT_TITLE_STATS_LIMIT,
    DEFAULT_TROPHY_TITLE_LIMIT,
    TitleStat,
    TrophyDetail,
    TrophyGroups,
    TrophySummary,
    TrophyTitle,
)

if TYPE_CHECKING:
    from curator.psn.trophy_client import TrophyClient

DEFAULT_TTL_SECONDS: Final = 15 * 60
CACHE_KEY_PREFIX: Final = "curator:psn:trophy"
NO_TARGET: Final = "-"
SUMMARY_KIND: Final = "summary"
TITLES_KIND: Final = "titles"

_SUMMARY: Final = TypeAdapter(TrophySummary)
_TITLES: Final = TypeAdapter(list[TrophyTitle])


class RedisLike(Protocol):
    async def get(self, name: str) -> bytes | str | None: ...

    async def set(self, name: str, value: str, ex: int | None = None) -> Any: ...


def _cache_key(kind: str, online_id: str | None, account_id: str | None) -> str:
    return f"{CACHE_KEY_PREFIX}:{kind}:{online_id or NO_TARGET}:{account_id or NO_TARGET}"


class CachedTrophyClient:
    def __init__(self, client: TrophyClient, redis: RedisLike, *, ttl_seconds: int = DEFAULT_TTL_SECONDS) -> None:
        self._client = client
        self._redis = redis
        self._ttl_seconds = ttl_seconds

    async def trophy_summary(self, online_id: str | None = None, account_id: str | None = None) -> TrophySummary:
        key = _cache_key(SUMMARY_KIND, online_id, account_id)
        cached = await self._redis.get(key)
        if cached is not None:
            return _SUMMARY.validate_json(cached)
        summary = await self._client.trophy_summary(online_id, account_id)
        await self._redis.set(key, _SUMMARY.dump_json(summary).decode(), ex=self._ttl_seconds)
        return summary

    async def trophy_titles(
        self,
        online_id: str | None = None,
        account_id: str | None = None,
        limit: int = DEFAULT_TROPHY_TITLE_LIMIT,
    ) -> list[TrophyTitle]:
        key = _cache_key(f"{TITLES_KIND}:{limit}", online_id, account_id)
        cached = await self._redis.get(key)
        if cached is not None:
            return _TITLES.validate_json(cached)
        titles = await self._client.trophy_titles(online_id, account_id, limit)
        await self._redis.set(key, _TITLES.dump_json(titles).decode(), ex=self._ttl_seconds)
        return titles

    async def trophy_titles_for_title(
        self,
        title_ids: list[str],
        online_id: str | None = None,
        account_id: str | None = None,
    ) -> list[TrophyTitle]:
        return await self._client.trophy_titles_for_title(title_ids, online_id, account_id)

    async def title_trophies(
        self,
        np_communication_id: str,
        platform: str,
        online_id: str | None = None,
        account_id: str | None = None,
        group: str = ALL_TROPHY_GROUPS,
        limit: int | None = None,
    ) -> list[TrophyDetail]:
        return await self._client.title_trophies(np_communication_id, platform, online_id, account_id, group, limit)

    async def trophy_groups(
        self,
        np_communication_id: str,
        platform: str,
        online_id: str | None = None,
        account_id: str | None = None,
    ) -> TrophyGroups:
        return await self._client.trophy_groups(np_communication_id, platform, online_id, account_id)

    async def title_stats(
        self,
        online_id: str | None = None,
        account_id: str | None = None,
        limit: int = DEFAULT_TITLE_STATS_LIMIT,
    ) -> list[TitleStat]:
        return await self._client.title_stats(online_id, account_id, limit)
