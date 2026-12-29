from __future__ import annotations

from dataclasses import dataclass
from datetime import datetime
from typing import Any, Final

from psycopg_pool import AsyncConnectionPool

ACTION_LINK_SUCCEEDED: Final = "link_succeeded"
ACTION_LINK_FAILED: Final = "link_failed"
ACTION_UNLINKED: Final = "unlinked"
ACTION_LIBRARY_REFRESH_REQUESTED: Final = "library_refresh_requested"
ACTION_TROPHY_FETCH: Final = "trophy_fetch"
ACTION_ACCOUNT_DELETED: Final = "account_deleted"
ACTION_ENRICHMENT_KEY_ADDED: Final = "enrichment_key_added"
ACTION_ENRICHMENT_KEY_REMOVED: Final = "enrichment_key_removed"
ACTION_ENRICHMENT_KEY_REJECTED: Final = "enrichment_key_rejected"
ACTION_FOLLOWED: Final = "followed"
ACTION_UNFOLLOWED: Final = "unfollowed"
ACTION_FRIEND_ADDED: Final = "friend_added"
ACTION_FRIEND_REMOVED: Final = "friend_removed"
ACTION_CHAT_GROUP_CREATED: Final = "chat_group_created"
ACTION_CHAT_MESSAGE_SENT: Final = "chat_message_sent"
ACTION_CHAT_MEMBERSHIP_CHANGED: Final = "chat_membership_changed"
ACTION_FRIEND_REQUEST_SENT: Final = "friend_request_sent"
ACTION_CHAT_GROUP_RENAMED: Final = "chat_group_renamed"
ACTION_LINK_REQUESTED: Final = "link_requested"
ACTION_LINK_REVERIFIED: Final = "link_reverified"
ACTION_IDENTITY_FETCH: Final = "identity_fetch"
ACTION_PRESENCE_FETCH: Final = "presence_fetch"
ACTION_DEVICES_FETCH: Final = "devices_fetch"
ACTION_FRIEND_REQUESTS_FETCH: Final = "friend_requests_fetch"
ACTION_PROFILE_LOOKUP: Final = "profile_lookup"
ACTION_STORE_SEARCH: Final = "store_search"
ACTION_DEVICE_LINK_CHECK: Final = "device_link_check"

OUTCOME_STARTED: Final = "started"
OUTCOME_COMPLETED: Final = "completed"
OUTCOME_FAILED: Final = "failed"

PSN_MUTATION_ACTIONS: Final[tuple[str, ...]] = (
    ACTION_FRIEND_ADDED,
    ACTION_FRIEND_REMOVED,
    ACTION_CHAT_GROUP_CREATED,
    ACTION_CHAT_MESSAGE_SENT,
    ACTION_CHAT_MEMBERSHIP_CHANGED,
    ACTION_FRIEND_REQUEST_SENT,
    ACTION_CHAT_GROUP_RENAMED,
)

LOG_ACTION_SQL: Final = "INSERT INTO account_action_log (identity_sub, action, detail) VALUES (%s, %s, %s)"
BEGIN_ACTION_SQL: Final = (
    "INSERT INTO account_action_log (identity_sub, action, detail, outcome) VALUES (%s, %s, %s, %s) RETURNING log_id"
)
FINISH_ACTION_SQL: Final = (
    "UPDATE account_action_log SET outcome = %s, detail = COALESCE(%s, detail) WHERE log_id = %s AND outcome = %s"
)
USER_ACTIONS_SQL: Final = (
    "SELECT log_id, identity_sub, action, detail, occurred_at, outcome FROM account_action_log "
    "WHERE identity_sub = %s ORDER BY occurred_at ASC"
)
COUNT_ATTEMPTS_SQL: Final = (
    "SELECT COUNT(*) FROM account_action_log WHERE identity_sub = %s AND action = ANY(%s) "
    "AND occurred_at >= %s AND outcome <> %s"
)
PURGE_ACTIONS_SQL: Final = "DELETE FROM account_action_log WHERE occurred_at < %s"
NO_LOG_ID_MESSAGE: Final = "account_action_log insert returned no log_id (action={})."
NOT_STARTED_MESSAGE: Final = "account_action_log row {} was not a started row; outcome not recorded."


@dataclass(frozen=True, slots=True)
class AccountActionLogEntry:
    log_id: str
    identity_sub: str
    action: str
    detail: str | None
    occurred_at: datetime
    outcome: str


class AccountActionLogRepository:
    def __init__(self, pool: AsyncConnectionPool) -> None:
        self._pool = pool

    async def log(self, identity_sub: str, action: str, detail: str | None = None) -> None:
        async with self._pool.connection() as conn, conn.cursor() as cur:
            await cur.execute(LOG_ACTION_SQL, (identity_sub, action, detail))

    async def begin(self, identity_sub: str, action: str, detail: str | None = None) -> str:
        async with self._pool.connection() as conn, conn.cursor() as cur:
            await cur.execute(BEGIN_ACTION_SQL, (identity_sub, action, detail, OUTCOME_STARTED))
            row = await cur.fetchone()
        if row is None:
            raise RuntimeError(NO_LOG_ID_MESSAGE.format(action))
        (log_id,) = row
        return str(log_id)

    async def finish(self, log_id: str, outcome: str, detail: str | None = None) -> None:
        async with self._pool.connection() as conn, conn.cursor() as cur:
            await cur.execute(FINISH_ACTION_SQL, (outcome, detail, log_id, OUTCOME_STARTED))
            updated = cur.rowcount
        if updated != 1:
            raise RuntimeError(NOT_STARTED_MESSAGE.format(log_id))

    async def list_for_user(self, identity_sub: str) -> list[AccountActionLogEntry]:
        async with self._pool.connection() as conn, conn.cursor() as cur:
            await cur.execute(USER_ACTIONS_SQL, (identity_sub,))
            rows = await cur.fetchall()
        return [_row_to_entry(row) for row in rows]

    async def count_since(self, identity_sub: str, actions: tuple[str, ...], since: datetime) -> int:
        async with self._pool.connection() as conn, conn.cursor() as cur:
            await cur.execute(COUNT_ATTEMPTS_SQL, (identity_sub, list(actions), since, OUTCOME_FAILED))
            row = await cur.fetchone()
        if row is None:
            return 0
        (attempts,) = row
        return int(attempts)

    async def purge_older_than(self, cutoff: datetime) -> int:
        async with self._pool.connection() as conn, conn.cursor() as cur:
            await cur.execute(PURGE_ACTIONS_SQL, (cutoff,))
            return cur.rowcount


def _row_to_entry(row: tuple[Any, ...]) -> AccountActionLogEntry:
    log_id, identity_sub, action, detail, occurred_at, outcome = row
    return AccountActionLogEntry(
        log_id=str(log_id),
        identity_sub=str(identity_sub),
        action=action,
        detail=detail,
        occurred_at=occurred_at,
        outcome=outcome,
    )
