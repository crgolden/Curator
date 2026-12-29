from __future__ import annotations

import asyncio
import time
import uuid
from collections.abc import Awaitable, Callable
from typing import Any, Final, Protocol

from curator.psn.session import RATE_LIMIT_MAX_REQUESTS, RATE_LIMIT_WINDOW_SECONDS

RATE_LIMIT_KEY: Final = "curator:psn:ratelimit"
EXPIRY_MARGIN_SECONDS: Final = 60


class RedisLike(Protocol):
    async def zremrangebyscore(self, name: str, min: float, max: float) -> int: ...

    async def zcard(self, name: str) -> int: ...

    async def zrange(self, name: str, start: int, end: int, *, withscores: bool = False) -> list[Any]: ...

    async def zadd(self, name: str, mapping: dict[str, float]) -> int: ...

    async def expire(self, name: str, seconds: int) -> bool: ...


class RedisRateLimiter:
    def __init__(
        self,
        redis: RedisLike,
        *,
        key: str = RATE_LIMIT_KEY,
        max_requests: int = RATE_LIMIT_MAX_REQUESTS,
        window_seconds: float = RATE_LIMIT_WINDOW_SECONDS,
        pause: Callable[[float], Awaitable[None]] = asyncio.sleep,
    ) -> None:
        self._pause = pause
        self._redis = redis
        self._key = key
        self._max_requests = max_requests
        self._window_seconds = window_seconds

    async def acquire(self) -> None:
        now = time.time()
        window_start = now - self._window_seconds
        await self._redis.zremrangebyscore(self._key, 0, window_start)
        count = await self._redis.zcard(self._key)
        if count >= self._max_requests:
            oldest = await self._redis.zrange(self._key, 0, 0, withscores=True)
            if oldest:
                _, oldest_score = oldest[0]
                wait = self._window_seconds - (now - oldest_score)
                if wait > 0:
                    await self._pause(wait)
        await self._redis.zadd(self._key, {str(uuid.uuid4()): time.time()})
        await self._redis.expire(self._key, int(self._window_seconds) + EXPIRY_MARGIN_SECONDS)
