from __future__ import annotations

from typing import Final

from psycopg_pool import AsyncConnectionPool

GET_PINNED_ACCOUNT_SQL: Final = "SELECT psn_account_id FROM psn_test_accounts WHERE identity_sub = %s"

PIN_ACCOUNT_SQL: Final = """
    INSERT INTO psn_test_accounts (identity_sub, psn_account_id, pinned_at)
    VALUES (%s, %s, now())
    ON CONFLICT (identity_sub) DO UPDATE SET
        psn_account_id = EXCLUDED.psn_account_id,
        pinned_at = now()
"""


class PinnedAccountRepository:
    def __init__(self, pool: AsyncConnectionPool) -> None:
        self._pool = pool

    async def get_pinned_account_id(self, identity_sub: str) -> str | None:
        async with self._pool.connection() as conn, conn.cursor() as cur:
            await cur.execute(GET_PINNED_ACCOUNT_SQL, (identity_sub,))
            row = await cur.fetchone()
        return str(row[0]) if row else None

    async def pin(self, identity_sub: str, psn_account_id: str) -> None:
        async with self._pool.connection() as conn, conn.cursor() as cur:
            await cur.execute(PIN_ACCOUNT_SQL, (identity_sub, psn_account_id))
