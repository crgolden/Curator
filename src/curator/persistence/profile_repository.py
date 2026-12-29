from __future__ import annotations

from dataclasses import dataclass
from typing import Final

from psycopg_pool import AsyncConnectionPool

GET_PROFILE_SETTINGS_SQL: Final = (
    "SELECT is_public, show_library, show_collections, show_trophies, show_identity "
    "FROM user_profiles WHERE identity_sub = %s"
)
UPSERT_PROFILE_SETTINGS_SQL: Final = (
    "INSERT INTO user_profiles "
    "(identity_sub, is_public, show_library, show_collections, show_trophies, show_identity) "
    "VALUES (%s, %s, %s, %s, %s, %s) "
    "ON CONFLICT (identity_sub) DO UPDATE SET "
    "is_public = EXCLUDED.is_public, "
    "show_library = EXCLUDED.show_library, "
    "show_collections = EXCLUDED.show_collections, "
    "show_trophies = EXCLUDED.show_trophies, "
    "show_identity = EXCLUDED.show_identity, "
    "updated_at = now()"
)


@dataclass(frozen=True, slots=True)
class ProfileSettings:
    is_public: bool
    show_library: bool
    show_collections: bool
    show_trophies: bool
    show_identity: bool


EVERYTHING_HIDDEN: Final = ProfileSettings(
    is_public=False, show_library=False, show_collections=False, show_trophies=False, show_identity=False
)


class ProfileRepository:
    def __init__(self, pool: AsyncConnectionPool) -> None:
        self._pool = pool

    async def get_settings(self, sub: str) -> ProfileSettings:
        async with self._pool.connection() as conn, conn.cursor() as cur:
            await cur.execute(GET_PROFILE_SETTINGS_SQL, (sub,))
            row = await cur.fetchone()

        if row is None:
            return EVERYTHING_HIDDEN
        is_public, show_library, show_collections, show_trophies, show_identity = row
        return ProfileSettings(
            is_public=is_public,
            show_library=show_library,
            show_collections=show_collections,
            show_trophies=show_trophies,
            show_identity=show_identity,
        )

    async def upsert_settings(
        self,
        sub: str,
        *,
        is_public: bool,
        show_library: bool,
        show_collections: bool,
        show_trophies: bool,
        show_identity: bool,
    ) -> None:
        params = (sub, is_public, show_library, show_collections, show_trophies, show_identity)
        async with self._pool.connection() as conn, conn.cursor() as cur:
            await cur.execute(UPSERT_PROFILE_SETTINGS_SQL, params)
