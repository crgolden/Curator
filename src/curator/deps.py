from __future__ import annotations

from http import HTTPStatus
from typing import Annotated, Final

from fastapi import Depends, HTTPException, Request
from opentelemetry import trace

from curator.caller_trace import name_caller
from curator.http_headers import AUTHORIZATION_HEADER, BEARER_SCHEME, WWW_AUTHENTICATE_HEADER
from curator.persistence.repository import LinkRecord, Repository
from curator.psn.safety import CHAT_WRITES, FRIEND_WRITES
from curator.token_validation import AuthorityUnavailableError, TokenClaims, TokenError, TokenValidatorLike

_BEARER_CHALLENGE = {WWW_AUTHENTICATE_HEADER: BEARER_SCHEME}

CURATOR_SCOPE = "curator"
EMAIL_CLAIM_REQUIRED_DETAIL = "email claim required"
BEARER_TOKEN_REQUIRED_DETAIL: Final = "Bearer token required."
SCOPE_REQUIRED_DETAIL: Final = "curator scope required."
ADMIN_CLAIM_REQUIRED_DETAIL: Final = "curator.admin claim required."

HARVEST_TROPHIES = "harvest_trophies"
HARVEST_IDENTITY = "harvest_identity"
HARVEST_PRESENCE = "harvest_presence"
HARVEST_DEVICES = "harvest_devices"

_PSN_CAPABILITIES = {
    HARVEST_TROPHIES,
    HARVEST_IDENTITY,
    HARVEST_PRESENCE,
    HARVEST_DEVICES,
    FRIEND_WRITES,
    CHAT_WRITES,
}

PREFERENCE_NOT_LINKED_DETAIL = "PSN account not linked."
PSN_AUTH_FAILED_DETAIL = "PSN authentication failed; re-link your account."
PREFERENCE_DISABLED_DETAIL: Final = "PSN data category '{}' is not enabled for this user"
UNKNOWN_CAPABILITY_MESSAGE: Final = "unknown PSN capability: {!r}"


def preference_disabled_detail(category: str) -> str:
    return PREFERENCE_DISABLED_DETAIL.format(category)


async def require_bearer(request: Request) -> TokenClaims:
    token = _extract_bearer_token(request)
    if token is None:
        raise HTTPException(
            status_code=HTTPStatus.UNAUTHORIZED,
            detail=BEARER_TOKEN_REQUIRED_DETAIL,
            headers=_BEARER_CHALLENGE,
        )

    validator: TokenValidatorLike = request.app.state.token_validator
    try:
        claims: TokenClaims = validator.validate(token)
    except AuthorityUnavailableError as exc:
        raise HTTPException(status_code=HTTPStatus.SERVICE_UNAVAILABLE, detail=str(exc)) from exc
    except TokenError as exc:
        raise HTTPException(
            status_code=HTTPStatus.UNAUTHORIZED,
            detail=str(exc),
            headers=_BEARER_CHALLENGE,
        ) from exc

    name_caller(trace.get_current_span(), claims)

    if not claims.has_scope(CURATOR_SCOPE):
        raise HTTPException(status_code=HTTPStatus.FORBIDDEN, detail=SCOPE_REQUIRED_DETAIL)

    repository: Repository = request.app.state.repository
    await repository.upsert_user(claims.sub)
    await repository.touch_login(claims.sub)

    return claims


async def optional_bearer(request: Request) -> TokenClaims | None:
    if _extract_bearer_token(request) is None:
        return None
    return await require_bearer(request)


def require_verified_caller(claims: Annotated[TokenClaims, Depends(require_bearer)]) -> TokenClaims:
    if not claims.email:
        raise HTTPException(status_code=HTTPStatus.FORBIDDEN, detail=EMAIL_CLAIM_REQUIRED_DETAIL)
    return claims


def require_admin(claims: Annotated[TokenClaims, Depends(require_bearer)]) -> TokenClaims:
    if not claims.is_admin:
        raise HTTPException(status_code=HTTPStatus.FORBIDDEN, detail=ADMIN_CLAIM_REQUIRED_DETAIL)
    return claims


async def require_preference(request: Request, sub: str, category: str) -> LinkRecord:
    assert category in _PSN_CAPABILITIES, UNKNOWN_CAPABILITY_MESSAGE.format(category)

    repository: Repository = request.app.state.repository
    link = await repository.get_link(sub)
    if link is None:
        raise HTTPException(status_code=HTTPStatus.NOT_FOUND, detail=PREFERENCE_NOT_LINKED_DETAIL)

    if getattr(link, category) is not True:
        raise HTTPException(status_code=HTTPStatus.FORBIDDEN, detail=preference_disabled_detail(category))

    return link


def _extract_bearer_token(request: Request) -> str | None:
    header = request.headers.get(AUTHORIZATION_HEADER)
    if not header:
        return None

    scheme, _, token = header.partition(" ")
    if scheme.lower() != BEARER_SCHEME.lower() or not token:
        return None
    return token
