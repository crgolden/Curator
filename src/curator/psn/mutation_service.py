from __future__ import annotations

from collections.abc import Callable, Coroutine
from datetime import UTC, datetime
from typing import Any, Final

from curator.psn import _identity
from curator.psn._identity import ACCOUNT_ID_KEY, SELF_PATH_ID
from curator.psn.account_client import AccountClient
from curator.psn.errors import NoPendingFriendRequestError
from curator.psn.models import SentMessage
from curator.psn.safety import CHAT_WRITES, FRIEND_WRITES, MutationGuard
from curator.psn.session import PsnSession
from curator.psn.social_client import GAMING_LOUNGE_URI, GROUP_ID_KEY, GROUPS_KEY, SocialClient, friend_url

NO_FRIEND_RELATION: Final = "no-friend"
INVITEES_KEY: Final = "invitees"
GROUP_NAME_KEY: Final = "groupName"
VALUE_KEY: Final = "value"
MESSAGE_TYPE_KEY: Final = "messageType"
BODY_KEY: Final = "body"
MESSAGE_UID_KEY: Final = "messageUid"
CREATED_TIMESTAMP_KEY: Final = "createdTimestamp"
TEXT_MESSAGE_TYPE: Final = 1
THREADS_SEGMENT: Final = "threads"
MESSAGES_SEGMENT: Final = "messages"
MEMBERS_SEGMENT: Final = "members"
MILLIS_PER_SECOND: Final = 1000
NO_PENDING_REQUEST_MESSAGE: Final = "{} has not sent a friend request."


def groups_url() -> str:
    return f"{GAMING_LOUNGE_URI}/{GROUPS_KEY}"


def group_url(group_id: str) -> str:
    return f"{groups_url()}/{group_id}"


def group_messages_url(group_id: str) -> str:
    return f"{group_url(group_id)}/{THREADS_SEGMENT}/{group_id}/{MESSAGES_SEGMENT}"


def group_invitees_url(group_id: str) -> str:
    return f"{group_url(group_id)}/{INVITEES_KEY}"


def group_member_url(group_id: str, account_id: str) -> str:
    return f"{group_url(group_id)}/{MEMBERS_SEGMENT}/{account_id}"


def _invitees(account_ids: list[str]) -> dict[str, list[dict[str, str]]]:
    return {INVITEES_KEY: [{ACCOUNT_ID_KEY: account_id} for account_id in account_ids]}


def _epoch_millis_iso(value: Any) -> str | None:
    if value is None:
        return None
    try:
        return datetime.fromtimestamp(int(value) / MILLIS_PER_SECOND, tz=UTC).isoformat()
    except TypeError, ValueError, OverflowError, OSError:
        return None


class MutationService:
    def __init__(self, session: PsnSession, guard: MutationGuard) -> None:
        self._session = session
        self._guard = guard
        self._account_client = AccountClient(session)
        self._social_client = SocialClient(session)

    async def _require(self, capability: str) -> None:
        live_account = await self._account_client.whoami()
        await self._guard.require_allowed(live_account, capability)

    async def _resolve_account_ids(self, online_ids: list[str] | None, account_ids: list[str] | None) -> list[str]:
        resolved = [await _identity.account_id_for(self._session, online_id, None) for online_id in (online_ids or [])]
        resolved += list(account_ids or [])
        return resolved

    async def create_group(
        self,
        online_ids: list[str] | None = None,
        account_ids: list[str] | None = None,
    ) -> str | None:
        await self._require(CHAT_WRITES)
        members = await self._resolve_account_ids(online_ids, account_ids)
        response = (await self._session.post(groups_url(), json=_invitees(members))).json()
        group_id = response.get(GROUP_ID_KEY)
        return str(group_id) if group_id is not None else None

    async def rename_group(self, group_id: str, name: str) -> None:
        await self._require(CHAT_WRITES)
        await self._session.patch(group_url(group_id), json={GROUP_NAME_KEY: {VALUE_KEY: name}})

    async def send_message(self, group_id: str, text: str) -> SentMessage:
        await self._require(CHAT_WRITES)
        data = (
            await self._session.post(
                group_messages_url(group_id), json={MESSAGE_TYPE_KEY: TEXT_MESSAGE_TYPE, BODY_KEY: text}
            )
        ).json()
        return SentMessage(
            message_uid=data.get(MESSAGE_UID_KEY), created_at=_epoch_millis_iso(data.get(CREATED_TIMESTAMP_KEY))
        )

    async def invite_to_group(
        self,
        group_id: str,
        online_ids: list[str] | None = None,
        account_ids: list[str] | None = None,
    ) -> str | None:
        await self._require(CHAT_WRITES)
        members = await self._resolve_account_ids(online_ids, account_ids)
        response = (await self._session.post(group_invitees_url(group_id), json=_invitees(members))).json()
        resulting_group_id = response.get(GROUP_ID_KEY)
        return str(resulting_group_id) if resulting_group_id is not None else None

    async def kick_from_group(
        self,
        group_id: str,
        online_id: str | None = None,
        account_id: str | None = None,
    ) -> None:
        await self._require(CHAT_WRITES)
        target_account_id = await _identity.account_id_for(self._session, online_id, account_id)
        await self._session.delete(group_member_url(group_id, target_account_id))

    async def leave_group(self, group_id: str) -> bool:
        await self._require(CHAT_WRITES)
        if group_id not in await self._social_client.chat_group_ids():
            return False
        await self._session.delete(group_member_url(group_id, SELF_PATH_ID))
        return True

    async def accept_friend(self, online_id: str | None = None, account_id: str | None = None) -> None:
        await self._require(FRIEND_WRITES)
        target_account_id = await _identity.account_id_for(self._session, online_id, account_id)
        await self._session.put(friend_url(target_account_id))

    async def send_friend_request(self, online_id: str) -> None:
        await self.accept_friend(online_id=online_id)

    async def accept_friend_request(self, online_id: str) -> None:
        await self._require(FRIEND_WRITES)
        pending = await self._social_client.friend_requests()
        requester = next(
            (user for user in pending if user.online_id is not None and user.online_id.lower() == online_id.lower()),
            None,
        )
        if requester is None:
            raise NoPendingFriendRequestError(NO_PENDING_REQUEST_MESSAGE.format(online_id))
        await self._session.put(friend_url(requester.account_id))

    async def remove_friend(self, online_id: str | None = None, account_id: str | None = None) -> bool:
        await self._require(FRIEND_WRITES)
        target_account_id = await _identity.account_id_for(self._session, online_id, account_id)
        standing = await self._social_client.friendship(account_id=target_account_id)
        if standing.relation == NO_FRIEND_RELATION:
            return False
        await self._session.delete(friend_url(target_account_id))
        return True


type MutationServiceFactory = Callable[[str], Coroutine[Any, Any, MutationService]]
