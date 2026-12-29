from __future__ import annotations

from datetime import UTC, datetime
from email.utils import parsedate_to_datetime
from typing import Any, Final

import httpx

from curator.http_headers import RETRY_AFTER_HEADER
from curator.psn.session import RateLimiter

RAWG_BASE_URL: Final = "https://api.rawg.io/api"
GENRES_PATH: Final = "/genres"
KEY_PARAM: Final = "key"
PAGE_SIZE_PARAM: Final = "page_size"
VALIDATION_PAGE_SIZE: Final = 1

MAX_PROVIDER_DETAIL_CHARS: Final = 300
REDACTED_PLACEHOLDER: Final = "[redacted]"
TRUNCATION_MARK: Final = "..."
REQUEST_FAILED_MESSAGE: Final = "RAWG request failed with status {status_code}"


class RawgApiError(Exception):
    def __init__(
        self,
        message: str,
        *,
        status_code: int,
        retry_after_seconds: float | None = None,
        provider_detail: str | None = None,
    ) -> None:
        super().__init__(message)
        self.status_code = status_code
        self.retry_after_seconds = retry_after_seconds
        self.provider_detail = provider_detail


def _response_detail(response: httpx.Response, api_key: str) -> str | None:
    try:
        text = response.text
    except httpx.ResponseNotRead:
        return None
    text = " ".join(text.split())
    if not text:
        return None
    if api_key:
        text = text.replace(api_key, REDACTED_PLACEHOLDER)
    if len(text) > MAX_PROVIDER_DETAIL_CHARS:
        text = text[:MAX_PROVIDER_DETAIL_CHARS] + TRUNCATION_MARK
    return text


def _parse_retry_after(response: httpx.Response) -> float | None:
    value = response.headers.get(RETRY_AFTER_HEADER)
    if value is None:
        return None
    value = value.strip()
    if value.isdigit():
        return float(value)
    try:
        retry_at = parsedate_to_datetime(value)
    except TypeError, ValueError:
        return None
    if retry_at.tzinfo is None:
        retry_at = retry_at.replace(tzinfo=UTC)
    return max((retry_at - datetime.now(UTC)).total_seconds(), 0.0)


class RawgClient:
    def __init__(self, client: httpx.AsyncClient, api_key: str, *, rate_limiter: RateLimiter | None = None) -> None:
        self._client = client
        self._api_key = api_key
        self._rate_limiter = rate_limiter

    async def validate_key(self) -> None:
        response = await self._get(
            f"{RAWG_BASE_URL}{GENRES_PATH}",
            params={KEY_PARAM: self._api_key, PAGE_SIZE_PARAM: VALIDATION_PAGE_SIZE},
        )
        self._raise_for_status(response)

    async def _get(self, url: str, *, params: dict[str, Any]) -> httpx.Response:
        if self._rate_limiter is not None:
            await self._rate_limiter.acquire()
        return await self._client.get(url, params=params)

    def _raise_for_status(self, response: httpx.Response) -> None:
        try:
            response.raise_for_status()
        except httpx.HTTPStatusError as exc:
            raise RawgApiError(
                REQUEST_FAILED_MESSAGE.format(status_code=exc.response.status_code),
                status_code=exc.response.status_code,
                retry_after_seconds=_parse_retry_after(exc.response),
                provider_detail=_response_detail(exc.response, self._api_key),
            ) from None
