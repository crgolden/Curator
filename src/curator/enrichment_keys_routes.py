from __future__ import annotations

import logging
from enum import StrEnum
from http import HTTPStatus
from typing import Annotated, Final

import httpx
from fastapi import APIRouter, Depends, HTTPException, Request, Response
from pydantic import BaseModel

from curator.audit.recorded import recorded, request_recorder
from curator.audit.repository import ACTION_ENRICHMENT_KEY_ADDED, ACTION_ENRICHMENT_KEY_REMOVED
from curator.deps import require_bearer
from curator.enrichment.opencritic_client import OpenCriticApiError, OpenCriticClient
from curator.enrichment.rawg_client import RawgApiError, RawgClient
from curator.logger_name import CURATOR_LOGGER_NAME
from curator.openapi_responses import (
    BAD_REQUEST_RESPONSES,
    BEARER_ERROR_RESPONSES,
)
from curator.persistence.crypto import TokenCrypto
from curator.persistence.enrichment_keys_repository import EnrichmentKeysRepository
from curator.token_validation import TokenClaims


class Provider(StrEnum):
    RAWG = "rawg"
    OPENCRITIC = "opencritic"


_PROVIDER_NAMES: Final[dict[Provider, str]] = {Provider.RAWG: "RAWG", Provider.OPENCRITIC: "OpenCritic"}

ENRICHMENT_KEYS_TAG: Final = "enrichment-keys"
ME_ENRICHMENT_KEYS_PATH: Final = "/me/enrichment-keys"
ME_ENRICHMENT_KEYS_PROVIDER_PATH: Final = ME_ENRICHMENT_KEYS_PATH + "/{provider}"

router = APIRouter(tags=[ENRICHMENT_KEYS_TAG])

EMPTY_API_KEY_DETAIL: Final = "api_key must not be empty."
KEY_REJECTED_DETAIL: Final = "{provider} rejected this API key. Check that it's correct and try again."
KEY_NOT_VALIDATED_DETAIL: Final = "Couldn't validate this {provider} key right now. Try again shortly."
PROVIDER_UNREACHABLE_DETAIL: Final = "Couldn't reach {provider} to validate this key. Try again shortly."
KEY_VALIDATION_FAILED_MESSAGE: Final = "%s key validation failed with status %s: %s"
NO_RESPONSE_BODY: Final = "<no response body>"

logger = logging.getLogger(CURATOR_LOGGER_NAME)


class EnrichmentKeyStatusResponse(BaseModel):
    rawg_configured: bool
    opencritic_configured: bool
    rawg_added_at: str | None
    opencritic_added_at: str | None
    rawg_key_rejected_at: str | None = None
    opencritic_key_rejected_at: str | None = None


class SetEnrichmentKeyRequest(BaseModel):
    api_key: str


@router.get(ME_ENRICHMENT_KEYS_PATH, responses=BEARER_ERROR_RESPONSES)
async def get_enrichment_key_status(
    request: Request, claims: Annotated[TokenClaims, Depends(require_bearer)]
) -> EnrichmentKeyStatusResponse:
    """Return whether the caller has a RAWG/OpenCritic key configured, and when each was added.

    Always answerable -- never 404s, even for a caller who has never configured either provider.
    """
    enrichment_keys_repository: EnrichmentKeysRepository = request.app.state.enrichment_keys_repository
    status = await enrichment_keys_repository.get_status(claims.sub)
    return EnrichmentKeyStatusResponse(
        rawg_configured=status.rawg_configured,
        opencritic_configured=status.opencritic_configured,
        rawg_added_at=status.rawg_added_at.isoformat() if status.rawg_added_at is not None else None,
        opencritic_added_at=status.opencritic_added_at.isoformat() if status.opencritic_added_at is not None else None,
        rawg_key_rejected_at=(
            status.rawg_key_rejected_at.isoformat() if status.rawg_key_rejected_at is not None else None
        ),
        opencritic_key_rejected_at=(
            status.opencritic_key_rejected_at.isoformat() if status.opencritic_key_rejected_at is not None else None
        ),
    )


@router.put(
    ME_ENRICHMENT_KEYS_PROVIDER_PATH,
    status_code=HTTPStatus.NO_CONTENT,
    responses=BAD_REQUEST_RESPONSES,
)
async def set_enrichment_key(
    provider: Provider,
    body: SetEnrichmentKeyRequest,
    request: Request,
    claims: Annotated[TokenClaims, Depends(require_bearer)],
) -> Response:
    """Set (or replace) the caller's key for ``provider``.

    :raises fastapi.HTTPException: 400, if ``api_key`` is empty/whitespace-only or was rejected by the
        provider as invalid. 503, if the provider couldn't be reached to validate the key -- the key is
        never persisted in either failure case, so the caller always gets a chance to correct it.
    """
    api_key = body.api_key.strip()
    if not api_key:
        raise HTTPException(status_code=HTTPStatus.BAD_REQUEST, detail=EMPTY_API_KEY_DETAIL)

    http_client: httpx.AsyncClient = request.app.state.http_client
    enrichment_keys_repository: EnrichmentKeysRepository = request.app.state.enrichment_keys_repository
    token_crypto: TokenCrypto = request.app.state.token_crypto

    async with recorded(request_recorder(request), claims.sub, ACTION_ENRICHMENT_KEY_ADDED, provider):
        await _validate_key(provider, api_key, http_client)
        key_enc = token_crypto.encrypt(api_key.encode())
        if provider == Provider.RAWG:
            await enrichment_keys_repository.upsert_rawg_key(claims.sub, key_enc)
        else:
            await enrichment_keys_repository.upsert_opencritic_key(claims.sub, key_enc)
    return Response(status_code=HTTPStatus.NO_CONTENT)


@router.delete(ME_ENRICHMENT_KEYS_PROVIDER_PATH, status_code=HTTPStatus.NO_CONTENT, responses=BEARER_ERROR_RESPONSES)
async def delete_enrichment_key(
    provider: Provider, request: Request, claims: Annotated[TokenClaims, Depends(require_bearer)]
) -> Response:
    """Delete the caller's key for ``provider``, if one is configured."""
    enrichment_keys_repository: EnrichmentKeysRepository = request.app.state.enrichment_keys_repository

    async with recorded(request_recorder(request), claims.sub, ACTION_ENRICHMENT_KEY_REMOVED, provider):
        if provider == Provider.RAWG:
            await enrichment_keys_repository.delete_rawg_key(claims.sub)
        else:
            await enrichment_keys_repository.delete_opencritic_key(claims.sub)
    return Response(status_code=HTTPStatus.NO_CONTENT)


async def _validate_key(provider: Provider, api_key: str, http_client: httpx.AsyncClient) -> None:
    provider_name = _PROVIDER_NAMES[provider]
    try:
        if provider == Provider.RAWG:
            await RawgClient(http_client, api_key).validate_key()
        else:
            await OpenCriticClient(http_client, api_key).validate_key()
    except (RawgApiError, OpenCriticApiError) as exc:
        logger.warning(
            KEY_VALIDATION_FAILED_MESSAGE,
            provider_name,
            exc.status_code,
            exc.provider_detail or NO_RESPONSE_BODY,
        )
        if exc.status_code in (HTTPStatus.UNAUTHORIZED, HTTPStatus.FORBIDDEN):
            raise HTTPException(
                status_code=HTTPStatus.BAD_REQUEST,
                detail=KEY_REJECTED_DETAIL.format(provider=provider_name),
            ) from None
        raise HTTPException(
            status_code=HTTPStatus.SERVICE_UNAVAILABLE,
            detail=KEY_NOT_VALIDATED_DETAIL.format(provider=provider_name),
        ) from None
    except httpx.HTTPError:
        raise HTTPException(
            status_code=HTTPStatus.SERVICE_UNAVAILABLE,
            detail=PROVIDER_UNREACHABLE_DETAIL.format(provider=provider_name),
        ) from None
