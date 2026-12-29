from __future__ import annotations

from http import HTTPStatus
from typing import Annotated, Final

from fastapi import APIRouter, Depends, HTTPException, Request
from pydantic import BaseModel

from curator.audit.recorded import recorded, request_recorder
from curator.audit.repository import ACTION_IDENTITY_FETCH
from curator.deps import (
    HARVEST_IDENTITY,
    PREFERENCE_NOT_LINKED_DETAIL,
    PSN_AUTH_FAILED_DETAIL,
    require_bearer,
    require_preference,
)
from curator.openapi_responses import (
    NOT_FOUND_RESPONSES,
)
from curator.psn.account_client import Account, AccountClient, AccountClientFactory
from curator.psn.errors import PsnAuthError
from curator.token_validation import TokenClaims

IDENTITY_TAG: Final = "identity"
IDENTITY_PATH: Final = "/identity"

router = APIRouter(tags=[IDENTITY_TAG])


class IdentityResponse(BaseModel):
    account_id: str
    online_id: str
    region: str | None


@router.get(IDENTITY_PATH, responses=NOT_FOUND_RESPONSES)
async def get_identity(request: Request, claims: Annotated[TokenClaims, Depends(require_bearer)]) -> IdentityResponse:
    """Return the caller's own PSN account identity.

    :raises fastapi.HTTPException: 404, if the caller has no PSN link; 403, if ``harvest_identity`` is not
        enabled for this user; 401, if PSN rejects the stored token.
    """
    await require_preference(request, claims.sub, HARVEST_IDENTITY)

    identity_client_factory: AccountClientFactory = request.app.state.identity_client_factory
    async with recorded(request_recorder(request), claims.sub, ACTION_IDENTITY_FETCH):
        try:
            client: AccountClient = await identity_client_factory(claims.sub)
        except RuntimeError as exc:
            raise HTTPException(status_code=HTTPStatus.NOT_FOUND, detail=PREFERENCE_NOT_LINKED_DETAIL) from exc

        try:
            account = await client.whoami()
        except PsnAuthError as exc:
            raise HTTPException(status_code=HTTPStatus.UNAUTHORIZED, detail=PSN_AUTH_FAILED_DETAIL) from exc

    return _response(account)


def _response(account: Account) -> IdentityResponse:
    return IdentityResponse(account_id=account.account_id, online_id=account.online_id, region=account.region)
