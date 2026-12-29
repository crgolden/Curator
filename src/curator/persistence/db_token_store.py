from __future__ import annotations

import json
import time
from datetime import UTC, datetime
from typing import Any, Final, Protocol

from curator.persistence.crypto import InvalidToken, TokenCrypto
from curator.persistence.repository import Repository
from curator.token_response import (
    ACCESS_TOKEN_EXPIRES_AT_KEY,
    ACCESS_TOKEN_KEY,
    EXPIRES_IN_KEY,
    REFRESH_TOKEN_EXPIRES_AT_KEY,
)

ACCESS_TOKEN_CACHE_PREFIX: Final = "curator:psn:access_token:"
_EPHEMERAL_KEYS: Final = frozenset({ACCESS_TOKEN_KEY, EXPIRES_IN_KEY, ACCESS_TOKEN_EXPIRES_AT_KEY})


class RedisLike(Protocol):
    async def get(self, name: str) -> bytes | str | None: ...

    async def set(self, name: str, value: str, ex: int | None = None) -> Any: ...

    async def delete(self, name: str) -> Any: ...


def access_token_cache_key(sub: str) -> str:
    return ACCESS_TOKEN_CACHE_PREFIX + sub


class DbTokenStore:
    def __init__(self, sub: str, repository: Repository, crypto: TokenCrypto, redis: RedisLike | None = None) -> None:
        self._sub = sub
        self._repository = repository
        self._crypto = crypto
        self._redis = redis

    async def load(self) -> dict[str, Any] | None:
        link = await self._repository.get_link(self._sub)
        if link is None:
            return None

        try:
            plaintext = self._crypto.decrypt(link.token_response_enc)
        except InvalidToken:
            return None

        try:
            durable = json.loads(plaintext)
        except json.JSONDecodeError:
            return None

        if not isinstance(durable, dict):
            return None

        cached = await self._load_cached_access_token()
        return {**durable, **cached} if cached is not None else durable

    async def save(self, token_response: dict[str, Any]) -> None:
        if not isinstance(token_response, dict) or not token_response.get(ACCESS_TOKEN_KEY):
            return

        durable = {key: value for key, value in token_response.items() if key not in _EPHEMERAL_KEYS}
        encrypted = self._crypto.encrypt(json.dumps(durable).encode())
        access_expires = _to_datetime(token_response.get(ACCESS_TOKEN_EXPIRES_AT_KEY))
        refresh_expires = _to_datetime(token_response.get(REFRESH_TOKEN_EXPIRES_AT_KEY))

        await self._repository.upsert_link(
            self._sub,
            encrypted,
            access_expires,
            refresh_expires,
        )
        await self._cache_access_token(token_response)

    async def clear(self) -> None:
        await self._repository.delete_link(self._sub)
        if self._redis is not None:
            await self._redis.delete(access_token_cache_key(self._sub))

    async def _cache_access_token(self, token_response: dict[str, Any]) -> None:
        if self._redis is None:
            return

        expires_at = token_response.get(ACCESS_TOKEN_EXPIRES_AT_KEY)
        if expires_at is None:
            return

        ttl_seconds = int(expires_at - time.time())
        if ttl_seconds <= 0:
            return

        ephemeral = {key: value for key, value in token_response.items() if key in _EPHEMERAL_KEYS}
        await self._redis.set(access_token_cache_key(self._sub), json.dumps(ephemeral), ex=ttl_seconds)

    async def _load_cached_access_token(self) -> dict[str, Any] | None:
        if self._redis is None:
            return None

        cached = await self._redis.get(access_token_cache_key(self._sub))
        if cached is None:
            return None

        try:
            data = json.loads(cached if isinstance(cached, str) else cached.decode())
        except json.JSONDecodeError, UnicodeDecodeError:
            return None

        return data if isinstance(data, dict) else None


def _to_datetime(value: Any) -> datetime | None:
    if value is None:
        return None
    return datetime.fromtimestamp(value, tz=UTC)
