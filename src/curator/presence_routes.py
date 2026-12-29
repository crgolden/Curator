from __future__ import annotations

from http import HTTPStatus
from typing import Annotated, Final

from fastapi import APIRouter, Depends, HTTPException, Request
from pydantic import BaseModel

from curator.audit.recorded import recorded, request_recorder
from curator.audit.repository import ACTION_PRESENCE_FETCH
from curator.deps import (
    HARVEST_PRESENCE,
    PREFERENCE_NOT_LINKED_DETAIL,
    PSN_AUTH_FAILED_DETAIL,
    require_bearer,
    require_preference,
)
from curator.openapi_responses import (
    NOT_FOUND_RESPONSES,
)
from curator.psn.errors import PsnAuthError
from curator.psn.models import Presence
from curator.psn.presence_client import PresenceClient, PresenceClientFactory
from curator.token_validation import TokenClaims

PRESENCE_TAG: Final = "presence"
PRESENCE_PATH: Final = "/presence"

router = APIRouter(tags=[PRESENCE_TAG])


class PresenceResponse(BaseModel):
    online_status: str | None
    platform: str | None
    last_online_date: str | None
    game_title: str | None


@router.get(PRESENCE_PATH, responses=NOT_FOUND_RESPONSES)
async def get_presence(request: Request, claims: Annotated[TokenClaims, Depends(require_bearer)]) -> PresenceResponse:
    """Return the caller's own current PSN online presence.

    :raises fastapi.HTTPException: 404, if the caller has no PSN link; 403, if ``harvest_presence`` is not
        enabled for this user; 401, if PSN rejects the stored token.
    """
    await require_preference(request, claims.sub, HARVEST_PRESENCE)

    presence_client_factory: PresenceClientFactory = request.app.state.presence_client_factory
    async with recorded(request_recorder(request), claims.sub, ACTION_PRESENCE_FETCH):
        try:
            client: PresenceClient = await presence_client_factory(claims.sub)
        except RuntimeError as exc:
            raise HTTPException(status_code=HTTPStatus.NOT_FOUND, detail=PREFERENCE_NOT_LINKED_DETAIL) from exc

        try:
            presence = await client.presence()
        except PsnAuthError as exc:
            raise HTTPException(status_code=HTTPStatus.UNAUTHORIZED, detail=PSN_AUTH_FAILED_DETAIL) from exc

    return _response(presence)


def _response(presence: Presence) -> PresenceResponse:
    return PresenceResponse(
        online_status=presence.online_status,
        platform=presence.platform,
        last_online_date=presence.last_online_date,
        game_title=presence.game_title,
    )
