from __future__ import annotations

import time
import uuid
from http import HTTPStatus
from typing import TYPE_CHECKING, Any, Final, Protocol
from urllib.parse import parse_qs, unquote, urlparse

import httpx
from tenacity import AsyncRetrying, retry_if_exception, stop_after_attempt, wait_exponential

from curator.http_client import shared_ssl_context
from curator.http_headers import (
    AUTHORIZATION_HEADER,
    BEARER_SCHEME,
    CONTENT_TYPE_HEADER,
    COOKIE_HEADER,
    DELETE_METHOD,
    FORM_URLENCODED_CONTENT_TYPE,
    GET_METHOD,
    LOCATION_HEADER,
    PATCH_METHOD,
    POST_METHOD,
    PUT_METHOD,
    USER_AGENT_HEADER,
)
from curator.psn.errors import PsnAuthError
from curator.token_response import (
    ACCESS_TOKEN_EXPIRES_AT_KEY,
    ACCESS_TOKEN_KEY,
    EXPIRES_IN_KEY,
    REFRESH_TOKEN_EXPIRES_AT_KEY,
    REFRESH_TOKEN_EXPIRES_IN_KEY,
    REFRESH_TOKEN_KEY,
    SCOPE_KEY,
)

if TYPE_CHECKING:
    from collections.abc import Callable, Coroutine, Mapping

_AUTH_BASE = "https://ca.account.sony.com/api/authz/v3/oauth"
AUTHORIZE_URL: Final = f"{_AUTH_BASE}/authorize"
TOKEN_URL: Final = f"{_AUTH_BASE}/token"
_TOKEN_REJECTION_STATUS_CODES: Final = frozenset(
    {HTTPStatus.BAD_REQUEST, HTTPStatus.UNAUTHORIZED, HTTPStatus.FORBIDDEN}
)
_CLIENT_ID = "09515159-7237-4370-9b40-3806e67c0891"
_SCOPE = "psn:mobile.v2.core psn:clientapp"
REDIRECT_URI: Final = "com.scee.psxandroid.scecompcall://redirect"

ACCESS_TYPE_PARAM: Final = "access_type"
OFFLINE_ACCESS_TYPE: Final = "offline"
CODE_PARAM: Final = "code"
ERROR_PARAM: Final = "error"
GRANT_TYPE_PARAM: Final = "grant_type"
AUTHORIZATION_CODE_GRANT: Final = "authorization_code"
REFRESH_TOKEN_GRANT: Final = "refresh_token"
NPSSO_COOKIE_NAME: Final = "npsso"
CLIENT_ID_PARAM: Final = "client_id"
REDIRECT_URI_PARAM: Final = "redirect_uri"
RESPONSE_TYPE_PARAM: Final = "response_type"
CORRELATION_ID_PARAM: Final = "cid"
TOKEN_FORMAT_PARAM: Final = "token_format"
JWT_TOKEN_FORMAT: Final = "jwt"
REQUESTED_WITH_HEADER: Final = "X-Requested-With"
ANDROID_APP_PACKAGE: Final = "com.scee.psxandroid"
ACCEPT_LANGUAGE_HEADER: Final = "Accept-Language"
ACCEPTED_LANGUAGES: Final = "en-US,en;q=0.9"
COUNTRY_HEADER: Final = "Country"
STOREFRONT_COUNTRY: Final = "US"
REQUEST_TIMEOUT_SECONDS: Final = 15.0
HTTPS_SCHEME: Final = "https"
PARENT_SEGMENT: Final = ".."
MAX_REJECTION_DETAIL_CHARS: Final = 200

NO_CREDENTIAL_MESSAGE: Final = (
    "No cached token and no npsso provided. Supply an npsso to authenticate for the first time."
)
NO_NPSSO_MESSAGE: Final = "No npsso cookie available to bootstrap a new session."
REJECTED_NPSSO_MESSAGE: Final = "Your npsso code has expired or is incorrect. Please generate a new one."
NO_CODE_MESSAGE: Final = "PSN authorization did not return a code (status {status_code})."
NO_REFRESH_TOKEN_MESSAGE: Final = "No refresh token available."
EXCHANGE_FAILED_MESSAGE: Final = "PSN token exchange failed ({status_code}): {detail}"
NO_EXPIRY_MESSAGE: Final = f"PSN's token response carried no usable {EXPIRES_IN_KEY}."
REQUEST_REJECTED_MESSAGE: Final = "PSN request unauthorized/forbidden ({status_code})."
FOREIGN_URL_MESSAGE: Final = "Refusing a PSN request to a non-PSN URL: {scheme}://{hostname}"
TRAVERSAL_MESSAGE: Final = "Refusing a PSN request whose path contains a traversal segment."

_BASIC_AUTH = "Basic MDk1MTUxNTktNzIzNy00MzcwLTliNDAtMzgwNmU2N2MwODkxOnVjUGprYTV0bnRCMktxc1A="
_TOKEN_USER_AGENT = "com.sony.snei.np.android.sso.share.oauth.versa.USER_AGENT"

_DEFAULT_USER_AGENT = (
    "Mozilla/5.0 (Linux; Android 10; K) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/135.0.0.0 Mobile Safari/537.36"
)

RATE_LIMIT_MAX_REQUESTS: Final = 300
RATE_LIMIT_WINDOW_SECONDS: Final = 15 * 60

RETRYABLE_METHODS = frozenset({GET_METHOD})
READ_ATTEMPTS = 3
UNRETRIED_ATTEMPTS = 1
RETRY_BACKOFF_MULTIPLIER_SECONDS = 0.5
RETRY_MAX_WAIT_SECONDS = 4.0

ALLOWED_HOSTS: frozenset[str] = frozenset(
    {
        "ca.account.sony.com",
        "m.np.playstation.com",
        "accounts.api.playstation.com",
        "dms.api.playstation.com",
        "us-prof.np.community.playstation.net",
    }
)


def npsso_cookie(npsso: str | None) -> str:
    return f"{NPSSO_COOKIE_NAME}={npsso}"


def is_transient_psn_failure(exception: BaseException) -> bool:
    if isinstance(exception, httpx.TransportError):
        return True
    if isinstance(exception, httpx.HTTPStatusError):
        return exception.response.status_code >= HTTPStatus.INTERNAL_SERVER_ERROR
    return False


class TokenStore(Protocol):
    async def load(self) -> dict[str, Any] | None: ...

    async def save(self, token_response: dict[str, Any]) -> None: ...

    async def clear(self) -> None: ...


class RateLimiter(Protocol):
    async def acquire(self) -> None: ...


class PsnSession:
    def __init__(
        self,
        npsso: str | None = None,
        *,
        token_store: TokenStore | None = None,
        rate_limiter: RateLimiter | None = None,
        client: httpx.AsyncClient | None = None,
    ) -> None:
        self._npsso = npsso
        self._token_store = token_store
        self._cid = str(uuid.UUID(int=uuid.getnode()))
        self._rate_limiter = rate_limiter
        self._client = client or httpx.AsyncClient(
            headers={
                USER_AGENT_HEADER: _DEFAULT_USER_AGENT,
                ACCEPT_LANGUAGE_HEADER: ACCEPTED_LANGUAGES,
                COUNTRY_HEADER: STOREFRONT_COUNTRY,
            },
            timeout=REQUEST_TIMEOUT_SECONDS,
            verify=shared_ssl_context(),
        )
        self.token_response: dict[str, Any] | None = None

    @classmethod
    async def restore(
        cls,
        npsso: str | None,
        token_store: TokenStore,
        *,
        rate_limiter: RateLimiter | None = None,
        client: httpx.AsyncClient | None = None,
    ) -> PsnSession:
        session = cls(npsso, token_store=token_store, rate_limiter=rate_limiter, client=client)
        saved = await token_store.load()
        if saved is not None:
            session.token_response = saved
        elif not npsso:
            raise ValueError(NO_CREDENTIAL_MESSAGE)
        return session

    async def aclose(self) -> None:
        await self._client.aclose()

    async def run_with_reauth[T](self, operation: Callable[[], Coroutine[Any, Any, T]]) -> T:
        try:
            return await operation()
        except PsnAuthError:
            if not await self._reauthenticate():
                raise
            return await operation()

    async def _reauthenticate(self) -> bool:
        if self.token_response is not None and self.token_response.get(REFRESH_TOKEN_KEY):
            try:
                await self._refresh()
                return True
            except PsnAuthError:
                pass
        if not self._npsso:
            return False
        self.token_response = None
        return True

    async def _ensure_fresh(self) -> None:
        if self.token_response is None:
            await self._bootstrap()
            return
        if self.token_response.get(ACCESS_TOKEN_EXPIRES_AT_KEY, 0) > time.time():
            return
        await self._refresh()

    async def _bootstrap(self) -> None:
        if not self._npsso:
            raise PsnAuthError(NO_NPSSO_MESSAGE)
        code = await self._authorization_code()
        await self._exchange(grant_type=AUTHORIZATION_CODE_GRANT, code=code)

    async def _authorization_code(self) -> str:
        headers = {
            COOKIE_HEADER: npsso_cookie(self._npsso),
            REQUESTED_WITH_HEADER: ANDROID_APP_PACKAGE,
        }
        params = {
            ACCESS_TYPE_PARAM: OFFLINE_ACCESS_TYPE,
            CLIENT_ID_PARAM: _CLIENT_ID,
            REDIRECT_URI_PARAM: REDIRECT_URI,
            SCOPE_KEY: _SCOPE,
            RESPONSE_TYPE_PARAM: CODE_PARAM,
            CORRELATION_ID_PARAM: self._cid,
        }
        response = await self._throttled_request(
            GET_METHOD,
            AUTHORIZE_URL,
            headers=headers,
            params=params,
            follow_redirects=False,
        )
        location = response.headers.get(LOCATION_HEADER)
        query = {} if location is None else parse_qs(urlparse(str(location)).query)
        if ERROR_PARAM in query:
            raise PsnAuthError(REJECTED_NPSSO_MESSAGE)
        if CODE_PARAM not in query:
            raise PsnAuthError(NO_CODE_MESSAGE.format(status_code=response.status_code))
        return str(query[CODE_PARAM][0])

    async def _refresh(self) -> None:
        if self.token_response is None or not self.token_response.get(REFRESH_TOKEN_KEY):
            raise PsnAuthError(NO_REFRESH_TOKEN_MESSAGE)
        await self._exchange(grant_type=REFRESH_TOKEN_GRANT, refresh_token=self.token_response[REFRESH_TOKEN_KEY])

    async def _exchange(self, *, grant_type: str, code: str | None = None, refresh_token: str | None = None) -> None:
        headers = {
            AUTHORIZATION_HEADER: _BASIC_AUTH,
            CONTENT_TYPE_HEADER: FORM_URLENCODED_CONTENT_TYPE,
            USER_AGENT_HEADER: _TOKEN_USER_AGENT,
        }
        data = {GRANT_TYPE_PARAM: grant_type, SCOPE_KEY: _SCOPE, TOKEN_FORMAT_PARAM: JWT_TOKEN_FORMAT}
        if code is not None:
            data.update({CODE_PARAM: code, REDIRECT_URI_PARAM: REDIRECT_URI, CORRELATION_ID_PARAM: self._cid})
        if refresh_token is not None:
            data[REFRESH_TOKEN_KEY] = refresh_token

        response = await self._throttled_request(POST_METHOD, TOKEN_URL, headers=headers, data=data)
        if response.status_code in _TOKEN_REJECTION_STATUS_CODES:
            raise PsnAuthError(
                EXCHANGE_FAILED_MESSAGE.format(
                    status_code=response.status_code, detail=response.text[:MAX_REJECTION_DETAIL_CHARS]
                )
            )
        response.raise_for_status()

        token: dict[str, Any] = response.json()
        expires_in = token.get(EXPIRES_IN_KEY)
        if not isinstance(expires_in, (int, float)):
            raise PsnAuthError(NO_EXPIRY_MESSAGE)
        now = time.time()
        token[ACCESS_TOKEN_EXPIRES_AT_KEY] = expires_in + now
        if REFRESH_TOKEN_EXPIRES_IN_KEY in token:
            token[REFRESH_TOKEN_EXPIRES_AT_KEY] = token[REFRESH_TOKEN_EXPIRES_IN_KEY] + now
        self.token_response = token
        if self._token_store is not None:
            await self._token_store.save(token)

    async def get(
        self,
        url: str,
        *,
        params: Mapping[str, Any] | None = None,
        headers: Mapping[str, str] | None = None,
    ) -> httpx.Response:
        return await self._request(GET_METHOD, url, params=params, headers=headers)

    async def post(
        self,
        url: str,
        *,
        json: Any = None,
        data: Any = None,
        params: Mapping[str, Any] | None = None,
        headers: Mapping[str, str] | None = None,
    ) -> httpx.Response:
        return await self._request(POST_METHOD, url, params=params, headers=headers, json=json, data=data)

    async def patch(
        self,
        url: str,
        *,
        json: Any = None,
        headers: Mapping[str, str] | None = None,
    ) -> httpx.Response:
        return await self._request(PATCH_METHOD, url, headers=headers, json=json)

    async def put(self, url: str, *, headers: Mapping[str, str] | None = None) -> httpx.Response:
        return await self._request(PUT_METHOD, url, headers=headers)

    async def delete(self, url: str, *, headers: Mapping[str, str] | None = None) -> httpx.Response:
        return await self._request(DELETE_METHOD, url, headers=headers)

    async def _request(self, method: str, url: str, **kwargs: Any) -> httpx.Response:
        attempts = READ_ATTEMPTS if method in RETRYABLE_METHODS else UNRETRIED_ATTEMPTS
        retrying = AsyncRetrying(
            stop=stop_after_attempt(attempts),
            wait=wait_exponential(multiplier=RETRY_BACKOFF_MULTIPLIER_SECONDS, max=RETRY_MAX_WAIT_SECONDS),
            retry=retry_if_exception(is_transient_psn_failure),
            reraise=True,
        )
        return await retrying(self._send_once, method, url, **kwargs)

    async def _send_once(
        self, method: str, url: str, *, headers: Mapping[str, str] | None = None, **kwargs: Any
    ) -> httpx.Response:
        await self._ensure_fresh()
        token_response = self.token_response
        assert token_response is not None
        authorized = dict(headers or {})
        authorized[AUTHORIZATION_HEADER] = f"{BEARER_SCHEME} {token_response[ACCESS_TOKEN_KEY]}"
        response = await self._throttled_request(method, url, headers=authorized, **kwargs)
        if response.status_code in (HTTPStatus.UNAUTHORIZED, HTTPStatus.FORBIDDEN):
            raise PsnAuthError(REQUEST_REJECTED_MESSAGE.format(status_code=response.status_code))
        response.raise_for_status()
        return response

    @staticmethod
    def _verified_url(url: str) -> str:
        parsed = urlparse(url)
        if parsed.scheme != HTTPS_SCHEME or parsed.hostname not in ALLOWED_HOSTS:
            raise ValueError(FOREIGN_URL_MESSAGE.format(scheme=parsed.scheme, hostname=parsed.hostname))
        if PARENT_SEGMENT in unquote(parsed.path).replace("\\", "/").split("/"):
            raise ValueError(TRAVERSAL_MESSAGE)
        return url

    async def _throttled_request(self, method: str, url: str, **kwargs: Any) -> httpx.Response:
        verified = self._verified_url(url)
        if self._rate_limiter is not None:
            await self._rate_limiter.acquire()
        return await self._client.request(method, verified, **kwargs)
