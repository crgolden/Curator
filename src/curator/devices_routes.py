from __future__ import annotations

from http import HTTPStatus
from typing import Annotated, Final

from fastapi import APIRouter, Depends, HTTPException, Request
from pydantic import BaseModel

from curator.audit.recorded import recorded, request_recorder
from curator.audit.repository import ACTION_DEVICES_FETCH
from curator.collections.repository import CollectionsRepository
from curator.deps import (
    HARVEST_DEVICES,
    PREFERENCE_NOT_LINKED_DETAIL,
    PSN_AUTH_FAILED_DETAIL,
    require_bearer,
    require_preference,
)
from curator.openapi_responses import (
    NOT_FOUND_RESPONSES,
)
from curator.psn.device_registrations import collapse_by_device_id
from curator.psn.errors import PsnAuthError
from curator.psn.models import AccountDevice
from curator.psn.social_client import SocialClient, SocialClientFactory
from curator.token_validation import TokenClaims

DEVICES_TAG: Final = "devices"
DEVICES_PATH: Final = "/devices"

router = APIRouter(tags=[DEVICES_TAG])


class AccountDeviceResponse(BaseModel):
    device_id: str | None
    device_type: str | None
    device_name: str | None
    activation_type: str | None
    activation_date: str | None
    deactivation_date: str | None
    linked_console_id: str | None = None


class DevicesResponse(BaseModel):
    devices: list[AccountDeviceResponse]


@router.get(DEVICES_PATH, responses=NOT_FOUND_RESPONSES)
async def get_devices(request: Request, claims: Annotated[TokenClaims, Depends(require_bearer)]) -> DevicesResponse:
    """Return the consoles/devices registered to the caller's own PSN account.

    :raises fastapi.HTTPException: 404, if the caller has no PSN link; 403, if ``harvest_devices`` is not
        enabled for this user; 401, if PSN rejects the stored token.
    """
    await require_preference(request, claims.sub, HARVEST_DEVICES)

    social_client_factory: SocialClientFactory = request.app.state.social_client_factory
    async with recorded(request_recorder(request), claims.sub, ACTION_DEVICES_FETCH):
        try:
            client: SocialClient = await social_client_factory(claims.sub)
        except RuntimeError as exc:
            raise HTTPException(status_code=HTTPStatus.NOT_FOUND, detail=PREFERENCE_NOT_LINKED_DETAIL) from exc

        try:
            devices = await client.devices()
        except PsnAuthError as exc:
            raise HTTPException(status_code=HTTPStatus.UNAUTHORIZED, detail=PSN_AUTH_FAILED_DETAIL) from exc

    collections_repository: CollectionsRepository = request.app.state.collections_repository
    console_id_by_device = await collections_repository.list_console_device_links(claims.sub)
    return DevicesResponse(
        devices=[_device_response(device, console_id_by_device) for device in collapse_by_device_id(devices)]
    )


def _device_response(device: AccountDevice, console_id_by_device: dict[str, str]) -> AccountDeviceResponse:
    return AccountDeviceResponse(
        device_id=device.device_id,
        device_type=device.device_type,
        device_name=device.device_name,
        activation_type=device.activation_type,
        activation_date=device.activation_date,
        deactivation_date=device.deactivation_date,
        linked_console_id=console_id_by_device.get(device.device_id) if device.device_id else None,
    )
