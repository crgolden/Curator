from __future__ import annotations

from collections.abc import Callable, Coroutine
from dataclasses import dataclass
from datetime import datetime
from typing import Any, Final, Protocol

from curator.persistence.crypto import TokenCrypto
from curator.persistence.db_token_store import DbTokenStore, RedisLike
from curator.persistence.repository import Repository
from curator.psn.errors import PsnAuthError
from curator.psn.npsso import NpssoError, parse_npsso

LINK_ERROR_INVALID_NPSSO = "invalid_npsso"
LINK_ERROR_AUTH_FAILED = "auth_failed"
LINK_ERROR_MISMATCH = "mismatch"
LINK_ERROR_UNVERIFIED = "unverified"
LINK_ERROR_MESSAGES: Final = {
    LINK_ERROR_MISMATCH: "emails do not match",
    LINK_ERROR_UNVERIFIED: "PSN email is not verified",
    LINK_ERROR_AUTH_FAILED: "PSN authentication failed",
}


class LinkError(Exception):
    def __init__(self, kind: str, message: str) -> None:
        super().__init__(message)
        self.kind = kind


class _Account(Protocol):
    @property
    def account_id(self) -> str: ...


class PsnAgentLike(Protocol):
    async def whoami(self) -> _Account: ...

    async def account_email_verified(self) -> tuple[str, bool] | None: ...


AgentFactory = Callable[..., Coroutine[Any, Any, PsnAgentLike]]


@dataclass(frozen=True)
class LinkResult:
    psn_account_id: str
    access_token_expires_at: datetime | None
    refresh_token_expires_at: datetime | None


def normalize_email(value: str) -> str:
    return value.strip().lower()


def emails_match(identity_email: str, psn_email: str, psn_verified: bool) -> bool:
    return psn_verified is True and normalize_email(identity_email) == normalize_email(psn_email)


async def link(
    sub: str,
    npsso: str,
    identity_email: str,
    *,
    repository: Repository,
    token_crypto: TokenCrypto,
    agent_factory: AgentFactory,
    redis: RedisLike | None = None,
) -> LinkResult:
    try:
        parse_npsso(npsso)
    except NpssoError as exc:
        raise LinkError(LINK_ERROR_INVALID_NPSSO, str(exc)) from exc

    agent = await agent_factory(sub, npsso=npsso)

    try:
        account = await agent.whoami()
        email_info = await agent.account_email_verified()
    except PsnAuthError as exc:
        await DbTokenStore(sub, repository, token_crypto, redis).clear()
        raise LinkError(LINK_ERROR_AUTH_FAILED, LINK_ERROR_MESSAGES[LINK_ERROR_AUTH_FAILED]) from exc

    if email_info is None:
        await DbTokenStore(sub, repository, token_crypto, redis).clear()
        raise LinkError(LINK_ERROR_UNVERIFIED, LINK_ERROR_MESSAGES[LINK_ERROR_UNVERIFIED])

    psn_email, psn_verified = email_info
    if not psn_verified:
        await DbTokenStore(sub, repository, token_crypto, redis).clear()
        raise LinkError(LINK_ERROR_UNVERIFIED, LINK_ERROR_MESSAGES[LINK_ERROR_UNVERIFIED])
    if normalize_email(identity_email) != normalize_email(psn_email):
        await DbTokenStore(sub, repository, token_crypto, redis).clear()
        raise LinkError(LINK_ERROR_MISMATCH, LINK_ERROR_MESSAGES[LINK_ERROR_MISMATCH])

    await repository.set_link_account(sub, account.account_id)
    await repository.touch_link_verified(sub)
    link_record = await repository.get_link(sub)
    return LinkResult(
        psn_account_id=account.account_id,
        access_token_expires_at=link_record.access_token_expires_at if link_record else None,
        refresh_token_expires_at=link_record.refresh_token_expires_at if link_record else None,
    )


async def unlink(
    sub: str, *, repository: Repository, token_crypto: TokenCrypto, redis: RedisLike | None = None
) -> None:
    await DbTokenStore(sub, repository, token_crypto, redis).clear()
