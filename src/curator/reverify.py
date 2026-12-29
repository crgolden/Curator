from __future__ import annotations

from typing import Final

from curator.audit.recorded import ActionRecorder, recorded
from curator.audit.repository import ACTION_LINK_REVERIFIED, OUTCOME_FAILED
from curator.link_service import AgentFactory, normalize_email
from curator.persistence.crypto import TokenCrypto
from curator.persistence.db_token_store import DbTokenStore, RedisLike
from curator.persistence.repository import Repository
from curator.psn.errors import PsnAuthError
from curator.token_validation import TokenClaims

REVERIFY_AUTH_FAILED = "auth_failed"
REVERIFY_PSN_UNAVAILABLE = "psn_unavailable"
REVERIFY_STALE_UNLINKED = "stale_unlinked"
VERIFIED_CALLER_MESSAGE: Final = "reverify_link requires a verified caller (claims.email must be set)"


async def reverify_link(
    claims: TokenClaims,
    *,
    repository: Repository,
    token_crypto: TokenCrypto,
    agent_factory: AgentFactory,
    recorder: ActionRecorder,
    redis: RedisLike | None = None,
) -> None:
    link = await repository.get_link(claims.sub)
    if link is None:
        return

    if link.last_verified_at is not None and claims.iat <= link.last_verified_at:
        return

    assert claims.email is not None, VERIFIED_CALLER_MESSAGE

    async with recorded(recorder, claims.sub, ACTION_LINK_REVERIFIED) as entry:
        try:
            agent = await agent_factory(claims.sub)
            email_info = await agent.account_email_verified()
        except PsnAuthError:
            entry.outcome = OUTCOME_FAILED
            entry.detail = REVERIFY_AUTH_FAILED
            await DbTokenStore(claims.sub, repository, token_crypto, redis).clear()
            return
        except Exception:
            entry.outcome = OUTCOME_FAILED
            entry.detail = REVERIFY_PSN_UNAVAILABLE
            return

        stale = (
            email_info is None
            or email_info[1] is not True
            or normalize_email(email_info[0]) != normalize_email(claims.email)
        )
        if stale:
            entry.detail = REVERIFY_STALE_UNLINKED
            await DbTokenStore(claims.sub, repository, token_crypto, redis).clear()
        else:
            await repository.touch_link_verified(claims.sub)
