from __future__ import annotations

from datetime import UTC, datetime
from email.utils import parsedate_to_datetime
from typing import Final

import httpx

from curator.http_headers import RETRY_AFTER_HEADER

OPENCRITIC_BASE_URL: Final = "https://opencritic-api.p.rapidapi.com"
GAME_PATH: Final = "/game"
RAPIDAPI_HOST_HEADER: Final = "x-rapidapi-host"
RAPIDAPI_KEY_HEADER: Final = "x-rapidapi-key"
PLATFORMS_PARAM: Final = "platforms"
VALIDATION_PLATFORM: Final = "ps5"
VALIDATION_PARAMS: Final[dict[str, str | int]] = {
    PLATFORMS_PARAM: VALIDATION_PLATFORM,
    "sort": "name",
    "order": "asc",
    "skip": 0,
}

MAX_PROVIDER_DETAIL_CHARS: Final = 300
REDACTED_PLACEHOLDER: Final = "[redacted]"
TRUNCATION_MARK: Final = "..."
REQUEST_FAILED_MESSAGE: Final = "OpenCritic request failed with status {status_code}"


class OpenCriticApiError(Exception):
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


class OpenCriticClient:
    def __init__(self, client: httpx.AsyncClient, rapidapi_key: str) -> None:
        self._client = client
        self._headers = {RAPIDAPI_HOST_HEADER: httpx.URL(OPENCRITIC_BASE_URL).host, RAPIDAPI_KEY_HEADER: rapidapi_key}

    async def validate_key(self) -> None:
        response = await self._client.get(
            f"{OPENCRITIC_BASE_URL}{GAME_PATH}",
            params=VALIDATION_PARAMS,
            headers=self._headers,
        )
        self._raise_for_status(response)

    def _raise_for_status(self, response: httpx.Response) -> None:
        try:
            response.raise_for_status()
        except httpx.HTTPStatusError as exc:
            raise OpenCriticApiError(
                REQUEST_FAILED_MESSAGE.format(status_code=exc.response.status_code),
                status_code=exc.response.status_code,
                retry_after_seconds=_parse_retry_after(exc.response),
                provider_detail=_response_detail(exc.response, self._headers[RAPIDAPI_KEY_HEADER]),
            ) from None
