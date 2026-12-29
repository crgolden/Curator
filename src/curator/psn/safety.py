from __future__ import annotations

import os
from datetime import UTC, datetime, timedelta
from typing import TYPE_CHECKING, Final, Protocol

from curator.psn.errors import MutationNotAllowedError

if TYPE_CHECKING:
    from curator.persistence.repository import LinkRecord
    from curator.psn.account_client import Account

DEFAULT_TEST_ONLINE_ID: Final = "curator-test-account"
TEST_ONLINE_ID_ENV_NAME: Final = "CURATOR_PSN_TEST_ONLINE_ID"
LEGACY_TEST_ONLINE_ID_ENV_NAME: Final = "PSNPY_TEST_ONLINE_ID"
_TEST_ONLINE_ID_ENV_NAMES: Final[tuple[str, ...]] = (TEST_ONLINE_ID_ENV_NAME, LEGACY_TEST_ONLINE_ID_ENV_NAME)

FRIEND_WRITES: Final = "allow_friend_writes"
CHAT_WRITES: Final = "allow_chat_writes"

MUTATION_DAILY_CAP: Final = 50
MUTATION_CAP_WINDOW: Final = timedelta(days=1)

NOT_THE_TEST_ACCOUNT_MESSAGE: Final = (
    "Authenticated as '{}', not the expected test account '{}'. "
    "Supply the test account's npsso and try again. Nothing was pinned."
)
NOTHING_PINNED_MESSAGE: Final = (
    "No test account is registered for this user. Mutations are confined to a pinned test "
    "account -- register one first."
)
NOT_THE_PINNED_ACCOUNT_MESSAGE: Final = (
    "Refusing to perform a mutating action as '{}'. Mutations are pinned to a different test account (id {})."
)
UNKNOWN_CAPABILITY_MESSAGE: Final = "unknown capability: {!r}"
NO_LINK_STORE_MESSAGE: Final = "No PSN link store is configured; refusing to mutate."
NO_LINKED_ACCOUNT_MESSAGE: Final = "No PSN account is linked; link one before making changes on PSN."
NOT_THE_LINKED_ACCOUNT_MESSAGE: Final = (
    "Refusing to perform a mutating action as '{}'. It is not the PSN account currently linked to this user."
)
CAPABILITY_NOT_ENABLED_MESSAGE: Final = "PSN capability '{}' is not enabled for this user."
DAILY_CAP_REACHED_MESSAGE: Final = (
    f"Daily PSN change limit reached ({MUTATION_DAILY_CAP} in 24 hours). Try again later."
)


def expected_test_online_id() -> str:
    for env_name in _TEST_ONLINE_ID_ENV_NAMES:
        value = os.environ.get(env_name)
        if value:
            return value
    return DEFAULT_TEST_ONLINE_ID


class PinnedAccountRepository(Protocol):
    async def get_pinned_account_id(self, identity_sub: str) -> str | None: ...

    async def pin(self, identity_sub: str, psn_account_id: str) -> None: ...


class LinkReader(Protocol):
    async def get_link(self, sub: str) -> LinkRecord | None: ...


class MutationCounter(Protocol):
    async def count_since(self, identity_sub: str, actions: tuple[str, ...], since: datetime) -> int: ...


class MutationGuard:
    def __init__(
        self,
        identity_sub: str,
        repository: PinnedAccountRepository,
        links: LinkReader | None = None,
        mutations: MutationCounter | None = None,
    ) -> None:
        self._identity_sub = identity_sub
        self._repository = repository
        self._links = links
        self._mutations = mutations

    async def register(self, account: Account) -> None:
        expected = expected_test_online_id()
        if account.online_id != expected:
            raise MutationNotAllowedError(NOT_THE_TEST_ACCOUNT_MESSAGE.format(account.online_id, expected))
        await self._repository.pin(self._identity_sub, account.account_id)

    async def require_pinned(self, live_account: Account) -> None:
        pinned_account_id = await self._repository.get_pinned_account_id(self._identity_sub)
        if pinned_account_id is None:
            raise MutationNotAllowedError(NOTHING_PINNED_MESSAGE)
        if live_account.account_id != pinned_account_id:
            raise MutationNotAllowedError(
                NOT_THE_PINNED_ACCOUNT_MESSAGE.format(live_account.online_id, pinned_account_id)
            )

    async def require_allowed(self, live_account: Account, capability: str) -> None:
        assert capability in (FRIEND_WRITES, CHAT_WRITES), UNKNOWN_CAPABILITY_MESSAGE.format(capability)
        if self._links is None:
            raise MutationNotAllowedError(NO_LINK_STORE_MESSAGE)

        link = await self._links.get_link(self._identity_sub)
        if link is None:
            raise MutationNotAllowedError(NO_LINKED_ACCOUNT_MESSAGE)
        if link.psn_account_id is None or live_account.account_id != link.psn_account_id:
            raise MutationNotAllowedError(NOT_THE_LINKED_ACCOUNT_MESSAGE.format(live_account.online_id))
        if getattr(link, capability) is not True:
            raise MutationNotAllowedError(CAPABILITY_NOT_ENABLED_MESSAGE.format(capability))

        await self._require_cap_remaining()

    async def _require_cap_remaining(self) -> None:
        if self._mutations is None:
            return
        from curator.audit.repository import PSN_MUTATION_ACTIONS

        since = datetime.now(UTC) - MUTATION_CAP_WINDOW
        attempts_including_this_one = await self._mutations.count_since(self._identity_sub, PSN_MUTATION_ACTIONS, since)
        if attempts_including_this_one > MUTATION_DAILY_CAP:
            raise MutationNotAllowedError(DAILY_CAP_REACHED_MESSAGE)
