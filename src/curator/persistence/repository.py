from __future__ import annotations

from dataclasses import dataclass, fields
from datetime import datetime
from typing import Final

from psycopg_pool import AsyncConnectionPool

UPSERT_USER_SQL: Final = (
    "INSERT INTO app_users (identity_sub) VALUES (%s) ON CONFLICT (identity_sub) DO UPDATE SET updated_at = now()"
)
USER_EXISTS_SQL: Final = "SELECT 1 FROM app_users WHERE identity_sub = %s"
USER_CREATED_AT_SQL: Final = "SELECT created_at FROM app_users WHERE identity_sub = %s"
TOUCH_LOGIN_SQL: Final = "UPDATE app_users SET last_login_at = now(), updated_at = now() WHERE identity_sub = %s"
DELETE_USER_SQL: Final = "DELETE FROM app_users WHERE identity_sub = %s"
UPSERT_LINK_SQL: Final = (
    "INSERT INTO psn_links "
    "(identity_sub, psn_account_id, token_response_enc, access_token_expires_at, "
    "refresh_token_expires_at) "
    "VALUES (%s, %s, %s, %s, %s) "
    "ON CONFLICT (identity_sub) DO UPDATE SET "
    "psn_account_id = COALESCE(EXCLUDED.psn_account_id, psn_links.psn_account_id), "
    "token_response_enc = EXCLUDED.token_response_enc, "
    "access_token_expires_at = EXCLUDED.access_token_expires_at, "
    "refresh_token_expires_at = EXCLUDED.refresh_token_expires_at, "
    "updated_at = now()"
)
SET_LINK_ACCOUNT_SQL: Final = "UPDATE psn_links SET psn_account_id = %s, updated_at = now() WHERE identity_sub = %s"
SET_PSN_PREFERENCES_SQL: Final = (
    "UPDATE psn_links SET harvest_trophies = %s, harvest_identity = %s, "
    "harvest_presence = %s, harvest_devices = %s, allow_friend_writes = %s, "
    "allow_chat_writes = %s, updated_at = now() WHERE identity_sub = %s"
)
TOUCH_LINK_VERIFIED_SQL: Final = "UPDATE psn_links SET last_verified_at = now() WHERE identity_sub = %s"
DELETE_LINK_SQL: Final = "DELETE FROM psn_links WHERE identity_sub = %s"


@dataclass(frozen=True)
class LinkRecord:
    psn_account_id: str | None
    token_response_enc: bytes
    access_token_expires_at: datetime | None
    refresh_token_expires_at: datetime | None
    linked_at: datetime
    updated_at: datetime
    last_verified_at: datetime | None
    harvest_trophies: bool = False
    harvest_identity: bool = False
    harvest_presence: bool = False
    harvest_devices: bool = False
    allow_friend_writes: bool = False
    allow_chat_writes: bool = False


_LINK_COLUMNS: Final = ", ".join(field.name for field in fields(LinkRecord))
GET_LINK_SQL: Final = f"SELECT {_LINK_COLUMNS} FROM psn_links WHERE identity_sub = %s"


class Repository:
    def __init__(self, pool: AsyncConnectionPool) -> None:
        self._pool = pool

    async def upsert_user(self, sub: str) -> None:
        async with self._pool.connection() as conn, conn.cursor() as cur:
            await cur.execute(UPSERT_USER_SQL, (sub,))

    async def user_exists(self, sub: str) -> bool:
        async with self._pool.connection() as conn, conn.cursor() as cur:
            await cur.execute(USER_EXISTS_SQL, (sub,))
            row = await cur.fetchone()
        return row is not None

    async def get_created_at(self, sub: str) -> datetime | None:
        async with self._pool.connection() as conn, conn.cursor() as cur:
            await cur.execute(USER_CREATED_AT_SQL, (sub,))
            row = await cur.fetchone()
        if row is None:
            return None
        created_at: datetime
        (created_at,) = row
        return created_at

    async def touch_login(self, sub: str) -> None:
        async with self._pool.connection() as conn, conn.cursor() as cur:
            await cur.execute(TOUCH_LOGIN_SQL, (sub,))

    async def get_link(self, sub: str) -> LinkRecord | None:
        async with self._pool.connection() as conn, conn.cursor() as cur:
            await cur.execute(GET_LINK_SQL, (sub,))
            row = await cur.fetchone()

        if row is None:
            return None
        return LinkRecord(*row)

    async def upsert_link(
        self,
        sub: str,
        token_response_enc: bytes,
        access_token_expires_at: datetime | None,
        refresh_token_expires_at: datetime | None,
        psn_account_id: str | None = None,
    ) -> None:
        params = (
            sub,
            psn_account_id,
            token_response_enc,
            access_token_expires_at,
            refresh_token_expires_at,
        )
        async with self._pool.connection() as conn, conn.cursor() as cur:
            await cur.execute(UPSERT_LINK_SQL, params)

    async def set_link_account(self, sub: str, psn_account_id: str) -> None:
        async with self._pool.connection() as conn, conn.cursor() as cur:
            await cur.execute(SET_LINK_ACCOUNT_SQL, (psn_account_id, sub))

    async def set_psn_preferences(
        self,
        sub: str,
        *,
        harvest_trophies: bool,
        harvest_identity: bool,
        harvest_presence: bool,
        harvest_devices: bool,
        allow_friend_writes: bool = False,
        allow_chat_writes: bool = False,
    ) -> None:
        params = (
            harvest_trophies,
            harvest_identity,
            harvest_presence,
            harvest_devices,
            allow_friend_writes,
            allow_chat_writes,
            sub,
        )
        async with self._pool.connection() as conn, conn.cursor() as cur:
            await cur.execute(SET_PSN_PREFERENCES_SQL, params)

    async def touch_link_verified(self, sub: str) -> None:
        async with self._pool.connection() as conn, conn.cursor() as cur:
            await cur.execute(TOUCH_LINK_VERIFIED_SQL, (sub,))

    async def delete_link(self, sub: str) -> None:
        async with self._pool.connection() as conn, conn.cursor() as cur:
            await cur.execute(DELETE_LINK_SQL, (sub,))

    async def delete_user(self, sub: str) -> None:
        async with self._pool.connection() as conn, conn.cursor() as cur:
            await cur.execute(DELETE_USER_SQL, (sub,))
