from __future__ import annotations

from enum import StrEnum
from http import HTTPStatus
from typing import Annotated, Final

import httpx
from fastapi import APIRouter, Depends, HTTPException, Request
from pydantic import BaseModel

from curator.audit.recorded import recorded, request_recorder
from curator.audit.repository import ACTION_DEVICE_LINK_CHECK, OUTCOME_FAILED
from curator.collections.console_model_defaults import default_capacity_gb
from curator.collections.repository import CollectionsRepository, UserConsole
from curator.deps import require_bearer
from curator.openapi_responses import (
    BAD_REQUEST_RESPONSES,
    BEARER_ERROR_RESPONSES,
    NOT_FOUND_RESPONSES,
)
from curator.persistence.repository import Repository
from curator.psn.device_registrations import collapse_by_device_id
from curator.psn.errors import PsnAuthError
from curator.psn.social_client import SocialClientFactory
from curator.psn.title_platform import ConsolePlatform, console_platform, platform_vocabulary_message
from curator.storage_devices_routes import StorageDeviceResponse, storage_device_response
from curator.token_validation import TokenClaims

CONSOLES_TAG: Final = "consoles"
CONSOLES_PATH: Final = "/consoles"
CONSOLE_PATH: Final = CONSOLES_PATH + "/{console_id}"
CONSOLE_INSTALLS_PATH: Final = CONSOLE_PATH + "/installs"
CONSOLE_DEVICE_LINK_PATH: Final = CONSOLE_PATH + "/device-link"
CONSOLE_INSTALL_MAP_PATH: Final = CONSOLE_PATH + "/install-map"
CONSOLE_INSTALLS_GAME_PATH: Final = CONSOLE_INSTALLS_PATH + "/{game_id}"

router = APIRouter(tags=[CONSOLES_TAG])

CONSOLE_NOT_LINKED_DETAIL: Final = "Console is not linked to a device."


CONSOLE_NOT_FOUND_DETAIL = "Console not found."


class ConsoleDeviceLinkState(StrEnum):
    LINKED = "linked"
    DEVICE_DEACTIVATED = "device_deactivated"
    DEVICE_MISSING = "device_missing"
    NOT_CHECKED = "not_checked"


class ConsoleDeviceLinkResponse(BaseModel):
    device_id: str
    state: ConsoleDeviceLinkState


class ConsoleRequest(BaseModel):
    name: str
    platform: str
    raw_capacity_gb: float | None = None
    model: str | None = None
    update_buffer_gb: float = 0.0
    routing_genres: list[str] = []
    fill_order: int = 0


class ConsoleUpdateRequest(BaseModel):
    name: str | None = None
    raw_capacity_gb: float | None = None
    update_buffer_gb: float | None = None
    routing_genres: list[str] | None = None
    fill_order: int | None = None


class ConsoleResponse(BaseModel):
    console_id: str
    name: str
    platform: str
    raw_capacity_gb: float
    model: str | None
    update_buffer_gb: float
    effective_capacity_gb: float
    routing_genres: list[str]
    fill_order: int
    capacity_is_default: bool = False
    device_link: ConsoleDeviceLinkResponse | None = None


class ConsoleInstallRequest(BaseModel):
    installed: bool


class ConsoleInstallResponse(BaseModel):
    console_id: str
    game_id: str
    installed: bool


class ConsoleInstallsResponse(BaseModel):
    game_ids: list[str]


class AttachedStorageDeviceInstalls(BaseModel):
    device: StorageDeviceResponse
    game_ids: list[str]


class ConsoleInstallMapResponse(BaseModel):
    game_ids: list[str]
    attached_devices: list[AttachedStorageDeviceInstalls]


def _console_platform(value: str) -> ConsolePlatform:
    try:
        return console_platform(value)
    except ValueError as exc:
        raise HTTPException(status_code=HTTPStatus.BAD_REQUEST, detail=platform_vocabulary_message()) from exc


def _to_response(
    console: UserConsole,
    *,
    capacity_is_default: bool = False,
    device_link: ConsoleDeviceLinkResponse | None = None,
) -> ConsoleResponse:
    return ConsoleResponse(
        console_id=console.console_id,
        name=console.name,
        platform=console.platform,
        raw_capacity_gb=console.raw_capacity_gb,
        model=console.model,
        update_buffer_gb=console.update_buffer_gb,
        effective_capacity_gb=console.effective_capacity_gb,
        routing_genres=list(console.routing_genres),
        fill_order=console.fill_order,
        capacity_is_default=capacity_is_default,
        device_link=device_link,
    )


async def _device_link_states(
    request: Request, sub: str, device_id_by_console: dict[str, str]
) -> dict[str, ConsoleDeviceLinkResponse]:
    if not device_id_by_console:
        return {}

    def unchecked() -> dict[str, ConsoleDeviceLinkResponse]:
        return {
            console_id: ConsoleDeviceLinkResponse(device_id=device_id, state=ConsoleDeviceLinkState.NOT_CHECKED)
            for console_id, device_id in device_id_by_console.items()
        }

    repository: Repository = request.app.state.repository
    link = await repository.get_link(sub)
    if link is None or link.harvest_devices is not True:
        return unchecked()

    social_client_factory: SocialClientFactory = request.app.state.social_client_factory
    async with recorded(request_recorder(request), sub, ACTION_DEVICE_LINK_CHECK) as entry:
        try:
            client = await social_client_factory(sub)
            devices = collapse_by_device_id(await client.devices())
        except (RuntimeError, PsnAuthError, httpx.HTTPError) as exc:
            entry.outcome = OUTCOME_FAILED
            entry.detail = type(exc).__name__
            return unchecked()

    listed = {device.device_id: device for device in devices if device.device_id}
    states: dict[str, ConsoleDeviceLinkResponse] = {}
    for console_id, device_id in device_id_by_console.items():
        device = listed.get(device_id)
        state: ConsoleDeviceLinkState
        if device is None:
            state = ConsoleDeviceLinkState.DEVICE_MISSING
        elif device.deactivation_date:
            state = ConsoleDeviceLinkState.DEVICE_DEACTIVATED
        else:
            state = ConsoleDeviceLinkState.LINKED
        states[console_id] = ConsoleDeviceLinkResponse(device_id=device_id, state=state)
    return states


@router.post(CONSOLES_PATH, status_code=HTTPStatus.CREATED, responses=BAD_REQUEST_RESPONSES)
async def create_console(
    request: Request, body: ConsoleRequest, claims: Annotated[TokenClaims, Depends(require_bearer)]
) -> ConsoleResponse:
    """Create a console for the caller.

    If ``raw_capacity_gb`` is omitted, it's auto-assigned from ``model`` (or a coarser platform-level
    default if ``model`` is absent/unrecognized) -- never refused for missing capacity, only flagged via
    ``capacity_is_default`` in the response so the caller can prompt for a correction rather than silently
    trusting a guess.

    :raises fastapi.HTTPException: 400, if ``platform`` is outside
        :data:`~curator.psn.title_platform.CONSOLE_PLATFORM_IDS` (``user_consoles.platform``'s own foreign
        key to ``platforms`` would reject it anyway; validating here first gives a clearer message than a
        raw constraint-violation 500).
    """
    platform = _console_platform(body.platform)

    capacity_is_default = body.raw_capacity_gb is None
    raw_capacity_gb = body.raw_capacity_gb
    if raw_capacity_gb is None:
        raw_capacity_gb, _matched_model = default_capacity_gb(body.platform, body.model)

    repository: CollectionsRepository = request.app.state.collections_repository
    console = await repository.create_console(
        claims.sub,
        name=body.name,
        platform=platform,
        raw_capacity_gb=raw_capacity_gb,
        update_buffer_gb=body.update_buffer_gb,
        routing_genres=tuple(body.routing_genres),
        fill_order=body.fill_order,
        model=body.model,
    )
    return _to_response(console, capacity_is_default=capacity_is_default)


@router.get(CONSOLES_PATH, responses=BEARER_ERROR_RESPONSES)
async def list_consoles(
    request: Request, claims: Annotated[TokenClaims, Depends(require_bearer)]
) -> list[ConsoleResponse]:
    """List every console the caller owns, ordered by ``fill_order``, each with its device link's state.

    PSN is asked about the linked devices only when at least one console is linked and the caller's
    ``harvest_devices`` preference is on; otherwise every link reports ``not_checked``.
    """
    repository: CollectionsRepository = request.app.state.collections_repository
    consoles = await repository.list_user_consoles(claims.sub)
    console_id_by_device = await repository.list_console_device_links(claims.sub)
    device_id_by_console = {console_id: device_id for device_id, console_id in console_id_by_device.items()}
    states = await _device_link_states(request, claims.sub, device_id_by_console)
    return [_to_response(console, device_link=states.get(console.console_id)) for console in consoles]


@router.get(CONSOLE_PATH, responses=NOT_FOUND_RESPONSES)
async def get_console(
    request: Request, console_id: str, claims: Annotated[TokenClaims, Depends(require_bearer)]
) -> ConsoleResponse:
    """Read one console.

    :raises fastapi.HTTPException: 404, if ``console_id`` doesn't belong to the caller.
    """
    repository: CollectionsRepository = request.app.state.collections_repository
    console = await repository.get_console(claims.sub, console_id)
    if console is None:
        raise HTTPException(status_code=HTTPStatus.NOT_FOUND, detail=CONSOLE_NOT_FOUND_DETAIL)
    return _to_response(console)


@router.patch(CONSOLE_PATH, responses=NOT_FOUND_RESPONSES)
async def update_console(
    request: Request,
    console_id: str,
    body: ConsoleUpdateRequest,
    claims: Annotated[TokenClaims, Depends(require_bearer)],
) -> ConsoleResponse:
    """Patch a console's editable fields.

    :raises fastapi.HTTPException: 404, if ``console_id`` doesn't belong to the caller.
    """
    repository: CollectionsRepository = request.app.state.collections_repository
    console = await repository.update_console(
        claims.sub,
        console_id,
        name=body.name,
        raw_capacity_gb=body.raw_capacity_gb,
        update_buffer_gb=body.update_buffer_gb,
        routing_genres=None if body.routing_genres is None else tuple(body.routing_genres),
        fill_order=body.fill_order,
    )
    if console is None:
        raise HTTPException(status_code=HTTPStatus.NOT_FOUND, detail=CONSOLE_NOT_FOUND_DETAIL)
    return _to_response(console)


@router.delete(CONSOLE_PATH, status_code=HTTPStatus.NO_CONTENT, responses=NOT_FOUND_RESPONSES)
async def delete_console(
    request: Request, console_id: str, claims: Annotated[TokenClaims, Depends(require_bearer)]
) -> None:
    """Delete a console. Cascades to its own install rows; any attached storage device is detached, not
    deleted -- see ``CollectionsRepository.delete_console``.

    :raises fastapi.HTTPException: 404, if ``console_id`` doesn't belong to the caller.
    """
    repository: CollectionsRepository = request.app.state.collections_repository
    deleted = await repository.delete_console(claims.sub, console_id)
    if not deleted:
        raise HTTPException(status_code=HTTPStatus.NOT_FOUND, detail=CONSOLE_NOT_FOUND_DETAIL)


class DeviceLinkRequest(BaseModel):
    device_id: str


@router.put(CONSOLE_DEVICE_LINK_PATH, status_code=HTTPStatus.NO_CONTENT, responses=NOT_FOUND_RESPONSES)
async def link_console_device(
    request: Request, console_id: str, body: DeviceLinkRequest, claims: Annotated[TokenClaims, Depends(require_bearer)]
) -> None:
    """Link this console to one of the caller's PSN-registered devices (see ``GET /devices``).

    Re-linking replaces whatever either side pointed at before. ``device_id`` is not validated against PSN.

    :raises fastapi.HTTPException: 404, if ``console_id`` doesn't belong to the caller.
    """
    repository: CollectionsRepository = request.app.state.collections_repository
    if await repository.get_console(claims.sub, console_id) is None:
        raise HTTPException(status_code=HTTPStatus.NOT_FOUND, detail=CONSOLE_NOT_FOUND_DETAIL)
    await repository.link_console_device(claims.sub, console_id, body.device_id)


@router.delete(CONSOLE_DEVICE_LINK_PATH, status_code=HTTPStatus.NO_CONTENT, responses=NOT_FOUND_RESPONSES)
async def unlink_console_device(
    request: Request, console_id: str, claims: Annotated[TokenClaims, Depends(require_bearer)]
) -> None:
    """Remove this console's device link, leaving both the console and the PSN device untouched.

    :raises fastapi.HTTPException: 404, if ``console_id`` doesn't belong to the caller or has no link.
    """
    repository: CollectionsRepository = request.app.state.collections_repository
    if await repository.get_console(claims.sub, console_id) is None:
        raise HTTPException(status_code=HTTPStatus.NOT_FOUND, detail=CONSOLE_NOT_FOUND_DETAIL)
    if not await repository.unlink_console_device(claims.sub, console_id):
        raise HTTPException(status_code=HTTPStatus.NOT_FOUND, detail=CONSOLE_NOT_LINKED_DETAIL)


@router.get(CONSOLE_INSTALLS_PATH, responses=NOT_FOUND_RESPONSES)
async def get_console_installs(
    request: Request, console_id: str, claims: Annotated[TokenClaims, Depends(require_bearer)]
) -> ConsoleInstallsResponse:
    """Every game id currently marked installed on this console's own built-in storage.

    :raises fastapi.HTTPException: 404, if ``console_id`` doesn't belong to the caller.
    """
    repository: CollectionsRepository = request.app.state.collections_repository
    if await repository.get_console(claims.sub, console_id) is None:
        raise HTTPException(status_code=HTTPStatus.NOT_FOUND, detail=CONSOLE_NOT_FOUND_DETAIL)
    game_ids = await repository.list_installed_game_ids(console_id)
    return ConsoleInstallsResponse(game_ids=sorted(game_ids))


@router.get(CONSOLE_INSTALL_MAP_PATH, responses=NOT_FOUND_RESPONSES)
async def get_console_install_map(
    request: Request, console_id: str, claims: Annotated[TokenClaims, Depends(require_bearer)]
) -> ConsoleInstallMapResponse:
    """Every install a collection's install column reads for one console, in one call: the game ids on
    the console's own built-in storage, and each storage device attached to it with the game ids on
    that device. The two are independent; neither is inferred from the other.

    :raises fastapi.HTTPException: 404, if ``console_id`` doesn't belong to the caller.
    """
    repository: CollectionsRepository = request.app.state.collections_repository
    console = await repository.get_console(claims.sub, console_id)
    if console is None:
        raise HTTPException(status_code=HTTPStatus.NOT_FOUND, detail=CONSOLE_NOT_FOUND_DETAIL)
    attached = [
        device
        for device in await repository.list_storage_devices(claims.sub)
        if device.console_id == console.console_id
    ]
    console_game_ids = await repository.list_installed_game_ids(console.console_id)
    device_game_ids = await repository.list_installed_game_ids_by_storage_device(
        [device.device_id for device in attached]
    )
    return ConsoleInstallMapResponse(
        game_ids=sorted(console_game_ids),
        attached_devices=[
            AttachedStorageDeviceInstalls(
                device=storage_device_response(device), game_ids=sorted(device_game_ids[device.device_id])
            )
            for device in attached
        ],
    )


@router.put(CONSOLE_INSTALLS_GAME_PATH, responses=NOT_FOUND_RESPONSES)
async def set_console_install(
    request: Request,
    console_id: str,
    game_id: str,
    body: ConsoleInstallRequest,
    claims: Annotated[TokenClaims, Depends(require_bearer)],
) -> ConsoleInstallResponse:
    """Set a game's current install state on a specific console's own built-in storage.

    :returns: The state just recorded.
    :raises fastapi.HTTPException: 404, if ``console_id`` doesn't belong to the caller -- ``console_id`` is
        a path parameter, but ownership is always re-checked against the caller's own token rather than
        trusted from the URL, so one user can never set install state on another user's console.
    """
    repository: CollectionsRepository = request.app.state.collections_repository
    if await repository.get_console(claims.sub, console_id) is None:
        raise HTTPException(status_code=HTTPStatus.NOT_FOUND, detail=CONSOLE_NOT_FOUND_DETAIL)

    await repository.set_console_install(console_id, game_id, body.installed)
    return ConsoleInstallResponse(console_id=console_id, game_id=game_id, installed=body.installed)
