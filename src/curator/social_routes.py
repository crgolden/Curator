from __future__ import annotations

from collections.abc import Callable, Coroutine
from http import HTTPStatus
from typing import Annotated, Any, Final

from fastapi import APIRouter, Depends, HTTPException, Request, Response
from pydantic import BaseModel, Field

from curator.audit.recorded import recorded, request_recorder
from curator.audit.repository import (
    ACTION_CHAT_GROUP_CREATED,
    ACTION_CHAT_GROUP_RENAMED,
    ACTION_CHAT_MEMBERSHIP_CHANGED,
    ACTION_FRIEND_ADDED,
    ACTION_FRIEND_REMOVED,
    ACTION_FRIEND_REQUEST_SENT,
    ACTION_FRIEND_REQUESTS_FETCH,
)
from curator.deps import (
    HARVEST_IDENTITY,
    PREFERENCE_NOT_LINKED_DETAIL,
    PSN_AUTH_FAILED_DETAIL,
    require_bearer,
    require_preference,
)
from curator.openapi_responses import (
    NOT_FOUND_OR_CONFLICT_OR_UNPROCESSABLE_RESPONSES,
    NOT_FOUND_OR_UNPROCESSABLE_RESPONSES,
    NOT_FOUND_RESPONSES,
)
from curator.psn.errors import MutationNotAllowedError, NoPendingFriendRequestError, PsnAuthError
from curator.psn.identifiers import (
    InvalidPsnIdentifierError,
    validate_account_id,
    validate_group_id,
    validate_online_id,
)
from curator.psn.mutation_service import MutationService, MutationServiceFactory
from curator.psn.safety import CHAT_WRITES, FRIEND_WRITES
from curator.psn.social_client import SocialClientFactory
from curator.token_validation import TokenClaims

SOCIAL_TAG: Final = "social"
ME_CHAT_GROUPS_PATH: Final = "/me/chat/groups"
ME_FRIEND_REQUESTS_PATH: Final = "/me/friend-requests"
ME_FRIENDS_ONLINE_PATH: Final = "/me/friends/{online_id}"
ME_CHAT_GROUP_PATH: Final = ME_CHAT_GROUPS_PATH + "/{group_id}"
ME_FRIEND_REQUESTS_ONLINE_PATH: Final = ME_FRIEND_REQUESTS_PATH + "/{online_id}"
ME_CHAT_GROUP_INVITEES_PATH: Final = ME_CHAT_GROUP_PATH + "/invitees"
ME_CHAT_GROUP_MEMBERS_ME_PATH: Final = ME_CHAT_GROUP_PATH + "/members/me"

router = APIRouter(tags=[SOCIAL_TAG])


NO_PENDING_REQUEST_DETAIL: Final = "no_pending_request"
NOTHING_SENT_DETAIL: Final = "{subject} nothing sent"
INVITING_DETAIL: Final = "{group_id} inviting {invitee_count}"
INVITED_DETAIL: Final = "{group_id} invited {invitee_count}"
LEAVING_DETAIL: Final = "{group_id} leaving"
LEFT_DETAIL: Final = "{group_id} left"
MIN_GROUP_NAME_LENGTH: Final = 1
MAX_GROUP_NAME_LENGTH: Final = 64


def nothing_sent_detail(subject: str) -> str:
    return NOTHING_SENT_DETAIL.format(subject=subject)


def inviting_detail(group_id: str, invitee_count: int) -> str:
    return INVITING_DETAIL.format(group_id=group_id, invitee_count=invitee_count)


def invited_detail(group_id: str, invitee_count: int) -> str:
    return INVITED_DETAIL.format(group_id=group_id, invitee_count=invitee_count)


def leaving_detail(group_id: str) -> str:
    return LEAVING_DETAIL.format(group_id=group_id)


def left_detail(group_id: str) -> str:
    return LEFT_DETAIL.format(group_id=group_id)


class CreateGroupRequest(BaseModel):
    online_ids: list[str] = []
    account_ids: list[str] = []


class CreateGroupResponse(BaseModel):
    group_id: str | None


class InviteToGroupRequest(BaseModel):
    online_ids: list[str] = []
    account_ids: list[str] = []


class InviteToGroupResponse(BaseModel):
    group_id: str | None


class RenameGroupRequest(BaseModel):
    name: str = Field(min_length=MIN_GROUP_NAME_LENGTH, max_length=MAX_GROUP_NAME_LENGTH)


class FriendRequestResponse(BaseModel):
    online_id: str | None
    account_id: str


class FriendRequestsResponse(BaseModel):
    requests: list[FriendRequestResponse]


@router.get(ME_FRIEND_REQUESTS_PATH, responses=NOT_FOUND_RESPONSES)
async def list_friend_requests(
    request: Request, claims: Annotated[TokenClaims, Depends(require_bearer)]
) -> FriendRequestsResponse:
    """List the friend requests other users have sent the caller. A live proxy; nothing is stored.

    :raises fastapi.HTTPException: 404, if the caller has no PSN link; 403, if ``harvest_identity`` is not
        enabled; 401, if PSN rejects the stored token.
    """
    await require_preference(request, claims.sub, HARVEST_IDENTITY)
    factory: SocialClientFactory = request.app.state.social_client_factory
    async with recorded(request_recorder(request), claims.sub, ACTION_FRIEND_REQUESTS_FETCH):
        try:
            client = await factory(claims.sub)
            pending = await client.friend_requests()
        except RuntimeError as exc:
            raise HTTPException(status_code=HTTPStatus.NOT_FOUND, detail=PREFERENCE_NOT_LINKED_DETAIL) from exc
        except PsnAuthError as exc:
            raise HTTPException(status_code=HTTPStatus.UNAUTHORIZED, detail=PSN_AUTH_FAILED_DETAIL) from exc
    return FriendRequestsResponse(
        requests=[FriendRequestResponse(online_id=user.online_id, account_id=user.account_id) for user in pending]
    )


@router.post(
    ME_FRIEND_REQUESTS_ONLINE_PATH,
    status_code=HTTPStatus.NO_CONTENT,
    responses=NOT_FOUND_OR_UNPROCESSABLE_RESPONSES,
)
async def send_friend_request(
    online_id: str, request: Request, claims: Annotated[TokenClaims, Depends(require_bearer)]
) -> Response:
    """Send a friend request to ``online_id`` from the caller's own PSN account.

    :raises fastapi.HTTPException: 422, if ``online_id`` is not a PSN online id; 404, if the caller has no
        PSN link; 403, if ``allow_friend_writes`` is not enabled or the mutation cap is spent; 401, if PSN
        rejects the stored token.
    """
    online_id = _valid(validate_online_id, online_id)
    await require_preference(request, claims.sub, FRIEND_WRITES)
    async with recorded(request_recorder(request), claims.sub, ACTION_FRIEND_REQUEST_SENT, online_id):
        service = await _service(request, claims.sub)
        await _run(service.send_friend_request(online_id))
    return Response(status_code=HTTPStatus.NO_CONTENT)


@router.put(
    ME_FRIENDS_ONLINE_PATH,
    status_code=HTTPStatus.NO_CONTENT,
    responses=NOT_FOUND_OR_CONFLICT_OR_UNPROCESSABLE_RESPONSES,
)
async def accept_friend(
    online_id: str, request: Request, claims: Annotated[TokenClaims, Depends(require_bearer)]
) -> Response:
    """Accept the friend request ``online_id`` has sent the caller. Never sends one.

    :raises fastapi.HTTPException: 422, if ``online_id`` is not a PSN online id; 404, if the caller has no
        PSN link; 403, if ``allow_friend_writes`` is not enabled or the mutation cap is spent; 409, if that
        user has sent no request, in which case nothing is sent to PSN; 401, if PSN rejects the stored token.
    """
    online_id = _valid(validate_online_id, online_id)
    await require_preference(request, claims.sub, FRIEND_WRITES)
    async with recorded(request_recorder(request), claims.sub, ACTION_FRIEND_ADDED, online_id):
        service = await _service(request, claims.sub)
        try:
            await _run(service.accept_friend_request(online_id))
        except NoPendingFriendRequestError as exc:
            raise HTTPException(status_code=HTTPStatus.CONFLICT, detail=NO_PENDING_REQUEST_DETAIL) from exc
    return Response(status_code=HTTPStatus.NO_CONTENT)


@router.delete(
    ME_FRIENDS_ONLINE_PATH,
    status_code=HTTPStatus.NO_CONTENT,
    responses=NOT_FOUND_OR_UNPROCESSABLE_RESPONSES,
)
async def remove_friend(
    online_id: str, request: Request, claims: Annotated[TokenClaims, Depends(require_bearer)]
) -> Response:
    """Remove ``online_id`` from the caller's PSN friends, or decline their pending request.

    Answers 204 without a PSN write when there is nothing between the two accounts, so a retried call
    cannot act twice.

    :raises fastapi.HTTPException: 422, if ``online_id`` is not a PSN online id; 404, if the caller has no
        PSN link; 403, if ``allow_friend_writes`` is not enabled or the mutation cap is spent; 401, if PSN
        rejects the stored token.
    """
    online_id = _valid(validate_online_id, online_id)
    await require_preference(request, claims.sub, FRIEND_WRITES)
    async with recorded(request_recorder(request), claims.sub, ACTION_FRIEND_REMOVED, online_id) as entry:
        service = await _service(request, claims.sub)
        if not await _run(service.remove_friend(online_id=online_id)):
            entry.detail = nothing_sent_detail(online_id)
    return Response(status_code=HTTPStatus.NO_CONTENT)


@router.post(
    ME_CHAT_GROUPS_PATH,
    responses=NOT_FOUND_OR_UNPROCESSABLE_RESPONSES,
)
async def create_chat_group(
    body: CreateGroupRequest, request: Request, claims: Annotated[TokenClaims, Depends(require_bearer)]
) -> CreateGroupResponse:
    """Create a PSN chat group with the given members, on the caller's own account.

    :raises fastapi.HTTPException: 422, if any member id is malformed; 404, if the caller has no PSN link;
        403, if ``allow_chat_writes`` is not enabled or the mutation cap is spent; 401, if PSN rejects the
        stored token.
    """
    online_ids = [_valid(validate_online_id, member) for member in body.online_ids]
    account_ids = [_valid(validate_account_id, member) for member in body.account_ids]
    await require_preference(request, claims.sub, CHAT_WRITES)
    async with recorded(request_recorder(request), claims.sub, ACTION_CHAT_GROUP_CREATED) as entry:
        service = await _service(request, claims.sub)
        group_id = await _run(service.create_group(online_ids=online_ids, account_ids=account_ids))
        entry.detail = group_id
    return CreateGroupResponse(group_id=group_id)


@router.patch(
    ME_CHAT_GROUP_PATH,
    status_code=HTTPStatus.NO_CONTENT,
    responses=NOT_FOUND_OR_UNPROCESSABLE_RESPONSES,
)
async def rename_chat_group(
    group_id: str,
    body: RenameGroupRequest,
    request: Request,
    claims: Annotated[TokenClaims, Depends(require_bearer)],
) -> Response:
    """Rename a PSN chat group the caller belongs to. Reversible by renaming again.

    :raises fastapi.HTTPException: 422, if ``group_id`` is not a PSN chat group id or the name is blank;
        404, if the caller has no PSN link; 403, if ``allow_chat_writes`` is not enabled or the mutation cap
        is spent; 401, if PSN rejects the stored token.
    """
    group_id = _valid(validate_group_id, group_id)
    await require_preference(request, claims.sub, CHAT_WRITES)
    async with recorded(request_recorder(request), claims.sub, ACTION_CHAT_GROUP_RENAMED, group_id):
        service = await _service(request, claims.sub)
        await _run(service.rename_group(group_id, body.name))
    return Response(status_code=HTTPStatus.NO_CONTENT)


@router.post(
    ME_CHAT_GROUP_INVITEES_PATH,
    responses=NOT_FOUND_OR_UNPROCESSABLE_RESPONSES,
)
async def invite_to_chat_group(
    group_id: str,
    body: InviteToGroupRequest,
    request: Request,
    claims: Annotated[TokenClaims, Depends(require_bearer)],
) -> InviteToGroupResponse:
    """Invite users to a PSN chat group the caller belongs to.

    The response names the group the invitees landed in. Inviting into a two-person DM makes PSN allocate a
    new group for all three members rather than growing the DM, so a client must read ``group_id`` from the
    response, not assume the path's.

    :raises fastapi.HTTPException: 422, if ``group_id`` or any member id is malformed; 404, if the caller
        has no PSN link; 403, if ``allow_chat_writes`` is not enabled or the mutation cap is spent; 401, if
        PSN rejects the stored token.
    """
    group_id = _valid(validate_group_id, group_id)
    online_ids = [_valid(validate_online_id, member) for member in body.online_ids]
    account_ids = [_valid(validate_account_id, member) for member in body.account_ids]
    await require_preference(request, claims.sub, CHAT_WRITES)
    invitee_count = len(online_ids) + len(account_ids)
    async with recorded(
        request_recorder(request), claims.sub, ACTION_CHAT_MEMBERSHIP_CHANGED, inviting_detail(group_id, invitee_count)
    ) as entry:
        service = await _service(request, claims.sub)
        resulting_group_id = await _run(
            service.invite_to_group(group_id, online_ids=online_ids, account_ids=account_ids)
        )
        entry.detail = invited_detail(resulting_group_id or group_id, invitee_count)
    return InviteToGroupResponse(group_id=resulting_group_id)


@router.delete(
    ME_CHAT_GROUP_MEMBERS_ME_PATH,
    status_code=HTTPStatus.NO_CONTENT,
    responses=NOT_FOUND_OR_UNPROCESSABLE_RESPONSES,
)
async def leave_chat_group(
    group_id: str, request: Request, claims: Annotated[TokenClaims, Depends(require_bearer)]
) -> Response:
    """Leave a PSN chat group. Not reversible from Curator -- rejoining needs an invite.

    Answers 204 without a PSN write when the caller is not a member, so a retried call cannot act twice.

    :raises fastapi.HTTPException: 422, if ``group_id`` is not a PSN chat group id; 404, if the caller has
        no PSN link; 403, if ``allow_chat_writes`` is not enabled or the mutation cap is spent; 401, if PSN
        rejects the stored token.
    """
    group_id = _valid(validate_group_id, group_id)
    await require_preference(request, claims.sub, CHAT_WRITES)
    async with recorded(
        request_recorder(request), claims.sub, ACTION_CHAT_MEMBERSHIP_CHANGED, leaving_detail(group_id)
    ) as entry:
        service = await _service(request, claims.sub)
        left = await _run(service.leave_group(group_id))
        entry.detail = left_detail(group_id) if left else nothing_sent_detail(group_id)
    return Response(status_code=HTTPStatus.NO_CONTENT)


def _valid(validator: Callable[[str], str], value: str) -> str:
    try:
        return validator(value)
    except InvalidPsnIdentifierError as exc:
        raise HTTPException(status_code=HTTPStatus.UNPROCESSABLE_ENTITY, detail=str(exc)) from exc


async def _service(request: Request, sub: str) -> MutationService:
    factory: MutationServiceFactory = request.app.state.mutation_service_factory
    try:
        return await factory(sub)
    except RuntimeError as exc:
        raise HTTPException(status_code=HTTPStatus.NOT_FOUND, detail=PREFERENCE_NOT_LINKED_DETAIL) from exc


async def _run[T](awaitable: Coroutine[Any, Any, T]) -> T:
    try:
        return await awaitable
    except MutationNotAllowedError as exc:
        raise HTTPException(status_code=HTTPStatus.FORBIDDEN, detail=str(exc)) from exc
    except PsnAuthError as exc:
        raise HTTPException(status_code=HTTPStatus.UNAUTHORIZED, detail=PSN_AUTH_FAILED_DETAIL) from exc
