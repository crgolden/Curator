from __future__ import annotations

import json
import urllib.request
from collections.abc import Callable
from dataclasses import dataclass
from datetime import UTC, datetime
from typing import Any, Final, Protocol, cast
from uuid import UUID

from joserfc import jwt
from joserfc.errors import InvalidKeyIdError, JoseError
from joserfc.jwk import KeySet, KeySetSerialization
from joserfc.jwt import ClaimsOption, JWTClaimsRegistry

from curator.settings import TRUE_SPELLING

SIGNING_ALGORITHM: Final = "RS256"

_DISCOVERY_FETCH_TIMEOUT_SECONDS: Final = 10.0

AUTHORITY_UNAVAILABLE_DETAIL: Final = "Identity is unavailable, so the bearer token could not be verified."
MISSING_SUB_MESSAGE: Final = "Token carries no sub claim."
SUB_NOT_A_USER_ID_MESSAGE: Final = "Token's sub claim is not a user id."
MISSING_IAT_MESSAGE: Final = "Token carries no iat claim."
UNVERIFIABLE_TOKEN_MESSAGE: Final = "Malformed or unverifiable token: {error}"

DISCOVERY_PATH: Final = "/.well-known/openid-configuration"
JWKS_URI_KEY: Final = "jwks_uri"

ISSUER_CLAIM: Final = "iss"
EXPIRY_CLAIM: Final = "exp"
SUB_CLAIM: Final = "sub"
EMAIL_CLAIM: Final = "email"
IAT_CLAIM: Final = "iat"
SCOPE_CLAIM: Final = "scope"
ADMIN_CLAIM: Final = "curator.admin"
CLIENT_ID_CLAIM: Final = "client_id"
TOKEN_ID_CLAIM: Final = "jti"


def discovery_url(authority: str) -> str:
    return f"{authority.rstrip('/')}{DISCOVERY_PATH}"


class TokenError(Exception):
    pass


class AuthorityUnavailableError(Exception):
    pass


@dataclass(frozen=True)
class TokenClaims:
    sub: str
    email: str | None
    iat: datetime
    scopes: tuple[str, ...]
    is_admin: bool = False
    client_id: str | None = None
    token_id: str | None = None

    def has_scope(self, scope: str) -> bool:
        return scope in self.scopes


class TokenValidatorLike(Protocol):
    def validate(self, token: str) -> TokenClaims: ...


def fetch_json(url: str) -> dict[str, Any]:
    with urllib.request.urlopen(url, timeout=_DISCOVERY_FETCH_TIMEOUT_SECONDS) as response:
        body: dict[str, Any] = json.loads(response.read())
        return body


class JwtValidator:
    def __init__(self, authority: str, fetch_json: Callable[[str], dict[str, Any]] = fetch_json) -> None:
        self._authority = authority.rstrip("/")
        self._fetch_json = fetch_json
        self._claims_registry = JWTClaimsRegistry(iss=ClaimsOption(essential=True, value=self._authority))
        self._keyset: KeySet | None = None

    def validate(self, token: str) -> TokenClaims:
        claims = self._decode(token)

        try:
            self._claims_registry.validate(claims)
        except JoseError as exc:
            raise TokenError(str(exc)) from exc

        sub = claims.get(SUB_CLAIM)
        if not sub:
            raise TokenError(MISSING_SUB_MESSAGE)
        try:
            identity_sub = UUID(str(sub))
        except ValueError as exc:
            raise TokenError(SUB_NOT_A_USER_ID_MESSAGE) from exc

        iat = claims.get(IAT_CLAIM)
        if iat is None:
            raise TokenError(MISSING_IAT_MESSAGE)

        return TokenClaims(
            sub=str(identity_sub),
            email=claims.get(EMAIL_CLAIM),
            iat=datetime.fromtimestamp(iat, tz=UTC),
            scopes=_parse_scopes(claims.get(SCOPE_CLAIM)),
            is_admin=_is_true(claims.get(ADMIN_CLAIM)),
            client_id=claims.get(CLIENT_ID_CLAIM),
            token_id=claims.get(TOKEN_ID_CLAIM),
        )

    def _decode(self, token: str) -> dict[str, Any]:
        keyset = self._ensure_keyset()
        try:
            return jwt.decode(token, keyset, algorithms=[SIGNING_ALGORITHM]).claims
        except InvalidKeyIdError:
            pass
        except JoseError as exc:
            raise TokenError(UNVERIFIABLE_TOKEN_MESSAGE.format(error=exc)) from exc

        keyset = self._ensure_keyset(force=True)
        try:
            return jwt.decode(token, keyset, algorithms=[SIGNING_ALGORITHM]).claims
        except JoseError as exc:
            raise TokenError(UNVERIFIABLE_TOKEN_MESSAGE.format(error=exc)) from exc

    def _ensure_keyset(self, *, force: bool = False) -> KeySet:
        if self._keyset is None or force:
            try:
                discovery = self._fetch_json(discovery_url(self._authority))
                jwks = cast(KeySetSerialization, self._fetch_json(discovery[JWKS_URI_KEY]))
                keyset = KeySet.import_key_set(jwks)
            except (OSError, ValueError, KeyError, JoseError) as exc:
                raise AuthorityUnavailableError(AUTHORITY_UNAVAILABLE_DETAIL) from exc
            self._keyset = keyset
        return self._keyset


def _is_true(raw: object) -> bool:
    if isinstance(raw, bool):
        return raw
    if isinstance(raw, str):
        return raw.lower() == TRUE_SPELLING
    return False


def _parse_scopes(raw: object) -> tuple[str, ...]:
    if isinstance(raw, (list, tuple)):
        return tuple(raw)
    if isinstance(raw, str):
        return tuple(raw.split())
    return ()
