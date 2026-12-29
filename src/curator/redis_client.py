from __future__ import annotations

from typing import Any, Final, cast

from redis.asyncio import Redis
from redis.asyncio.retry import Retry
from redis.backoff import ExponentialBackoff
from redis.exceptions import ConnectionError as RedisConnectionError
from redis.exceptions import TimeoutError as RedisTimeoutError

from curator.persistence.config import ConfigError
from curator.settings import REDIS_HOST, REDIS_PORT, REDIS_SSL, Settings

HEALTH_CHECK_INTERVAL_SECONDS: Final = 30
RETRY_BACKOFF_BASE_SECONDS: Final = 0.1
RETRY_BACKOFF_CAP_SECONDS: Final = 1.0
RETRY_COUNT: Final = 3

INCOMPLETE_REDIS_MESSAGE: Final = f"{REDIS_HOST} is set without {REDIS_PORT} and {REDIS_SSL}."


def build_redis_client(settings: Settings) -> Redis | None:
    if not settings.redis_host:
        return None
    if settings.redis_port is None or settings.redis_ssl is None:
        raise ConfigError(INCOMPLETE_REDIS_MESSAGE, REDIS_PORT)
    return Redis(
        host=settings.redis_host,
        port=settings.redis_port,
        password=settings.redis_password,
        ssl=settings.redis_ssl,
        socket_keepalive=True,
        health_check_interval=HEALTH_CHECK_INTERVAL_SECONDS,
        retry=Retry(ExponentialBackoff(base=RETRY_BACKOFF_BASE_SECONDS, cap=RETRY_BACKOFF_CAP_SECONDS), RETRY_COUNT),
        retry_on_error=[RedisConnectionError, RedisTimeoutError],
    )


class RedisAdapter:
    def __init__(self, redis: Redis) -> None:
        self._redis = redis

    async def get(self, name: str) -> bytes | str | None:
        return await self._redis.get(name)

    async def set(self, name: str, value: str, ex: int | None = None) -> Any:
        return await self._redis.set(name, value, ex=ex)

    async def delete(self, name: str) -> int:
        return await self._redis.delete(name)

    async def zremrangebyscore(self, name: str, min: float, max: float) -> int:
        return await self._redis.zremrangebyscore(name, min, max)

    async def zcard(self, name: str) -> int:
        return await self._redis.zcard(name)

    async def zrange(self, name: str, start: int, end: int, *, withscores: bool = False) -> list[Any]:
        return cast(list[Any], await self._redis.zrange(name, start, end, withscores=withscores))

    async def zadd(self, name: str, mapping: dict[str, float]) -> int:
        return cast(int, await self._redis.zadd(name, mapping))

    async def expire(self, name: str, seconds: int) -> bool:
        return await self._redis.expire(name, seconds)
