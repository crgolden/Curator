from __future__ import annotations

from dataclasses import dataclass
from datetime import datetime
from typing import Final

from psycopg_pool import AsyncConnectionPool

GET_KEY_STATUS_SQL: Final = (
    "SELECT rawg_api_key_enc, opencritic_api_key_enc, rawg_added_at, opencritic_added_at, "
    "rawg_key_rejected_at, opencritic_key_rejected_at "
    "FROM user_enrichment_keys WHERE identity_sub = %s"
)
GET_KEY_MATERIAL_SQL: Final = (
    "SELECT rawg_api_key_enc, opencritic_api_key_enc FROM user_enrichment_keys WHERE identity_sub = %s"
)
CLEARS_RAWG_REJECTION: Final = "rawg_key_rejected_at = NULL"
CLEARS_OPENCRITIC_REJECTION: Final = "opencritic_key_rejected_at = NULL"
UPSERT_RAWG_KEY_SQL: Final = (
    "INSERT INTO user_enrichment_keys (identity_sub, rawg_api_key_enc, rawg_added_at) "
    "VALUES (%s, %s, now()) "
    "ON CONFLICT (identity_sub) DO UPDATE SET "
    "rawg_api_key_enc = EXCLUDED.rawg_api_key_enc, rawg_added_at = now(), "
    f"{CLEARS_RAWG_REJECTION}, updated_at = now()"
)
UPSERT_OPENCRITIC_KEY_SQL: Final = (
    "INSERT INTO user_enrichment_keys (identity_sub, opencritic_api_key_enc, opencritic_added_at) "
    "VALUES (%s, %s, now()) "
    "ON CONFLICT (identity_sub) DO UPDATE SET "
    "opencritic_api_key_enc = EXCLUDED.opencritic_api_key_enc, opencritic_added_at = now(), "
    f"{CLEARS_OPENCRITIC_REJECTION}, updated_at = now()"
)
MARK_RAWG_KEY_REJECTED_SQL: Final = (
    "UPDATE user_enrichment_keys SET rawg_key_rejected_at = now() WHERE identity_sub = %s"
)
MARK_OPENCRITIC_KEY_REJECTED_SQL: Final = (
    "UPDATE user_enrichment_keys SET opencritic_key_rejected_at = now() WHERE identity_sub = %s"
)
DELETE_RAWG_KEY_SQL: Final = (
    "UPDATE user_enrichment_keys SET rawg_api_key_enc = NULL, rawg_added_at = NULL, "
    "updated_at = now() WHERE identity_sub = %s"
)
DELETE_OPENCRITIC_KEY_SQL: Final = (
    "UPDATE user_enrichment_keys SET opencritic_api_key_enc = NULL, opencritic_added_at = NULL, "
    "updated_at = now() WHERE identity_sub = %s"
)


@dataclass(frozen=True, slots=True)
class EnrichmentKeyStatus:
    rawg_configured: bool
    opencritic_configured: bool
    rawg_added_at: datetime | None
    opencritic_added_at: datetime | None
    rawg_key_rejected_at: datetime | None = None
    opencritic_key_rejected_at: datetime | None = None


NOTHING_CONFIGURED: Final = EnrichmentKeyStatus(
    rawg_configured=False, opencritic_configured=False, rawg_added_at=None, opencritic_added_at=None
)


class EnrichmentKeysRepository:
    def __init__(self, pool: AsyncConnectionPool) -> None:
        self._pool = pool

    async def get_status(self, sub: str) -> EnrichmentKeyStatus:
        async with self._pool.connection() as conn, conn.cursor() as cur:
            await cur.execute(GET_KEY_STATUS_SQL, (sub,))
            row = await cur.fetchone()

        if row is None:
            return NOTHING_CONFIGURED
        rawg_key, opencritic_key, rawg_added_at, opencritic_added_at, rawg_rejected_at, opencritic_rejected_at = row
        return EnrichmentKeyStatus(
            rawg_configured=rawg_key is not None,
            opencritic_configured=opencritic_key is not None,
            rawg_added_at=rawg_added_at,
            opencritic_added_at=opencritic_added_at,
            rawg_key_rejected_at=rawg_rejected_at,
            opencritic_key_rejected_at=opencritic_rejected_at,
        )

    async def get_decrypted_key_material(self, sub: str) -> tuple[bytes | None, bytes | None]:
        async with self._pool.connection() as conn, conn.cursor() as cur:
            await cur.execute(GET_KEY_MATERIAL_SQL, (sub,))
            row = await cur.fetchone()
        if row is None:
            return None, None
        rawg_key, opencritic_key = row
        return rawg_key, opencritic_key

    async def upsert_rawg_key(self, sub: str, key_enc: bytes) -> None:
        async with self._pool.connection() as conn, conn.cursor() as cur:
            await cur.execute(UPSERT_RAWG_KEY_SQL, (sub, key_enc))

    async def upsert_opencritic_key(self, sub: str, key_enc: bytes) -> None:
        async with self._pool.connection() as conn, conn.cursor() as cur:
            await cur.execute(UPSERT_OPENCRITIC_KEY_SQL, (sub, key_enc))

    async def mark_rawg_key_rejected(self, sub: str) -> None:
        async with self._pool.connection() as conn, conn.cursor() as cur:
            await cur.execute(MARK_RAWG_KEY_REJECTED_SQL, (sub,))

    async def mark_opencritic_key_rejected(self, sub: str) -> None:
        async with self._pool.connection() as conn, conn.cursor() as cur:
            await cur.execute(MARK_OPENCRITIC_KEY_REJECTED_SQL, (sub,))

    async def delete_rawg_key(self, sub: str) -> None:
        async with self._pool.connection() as conn, conn.cursor() as cur:
            await cur.execute(DELETE_RAWG_KEY_SQL, (sub,))

    async def delete_opencritic_key(self, sub: str) -> None:
        async with self._pool.connection() as conn, conn.cursor() as cur:
            await cur.execute(DELETE_OPENCRITIC_KEY_SQL, (sub,))
