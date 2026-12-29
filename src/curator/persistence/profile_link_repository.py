from __future__ import annotations

from dataclasses import dataclass
from typing import Final

from psycopg_pool import AsyncConnectionPool

HANDLE_PLACEHOLDER: Final = "{handle}"

LIST_LINK_SITES_SQL: Final = (
    "SELECT site_key, display_name, url_template, sort_order FROM profile_link_sites ORDER BY sort_order"
)
LIST_USER_LINKS_SQL: Final = (
    "SELECT s.site_key, s.display_name, l.handle, s.url_template "
    "FROM user_profile_links l JOIN profile_link_sites s ON s.site_key = l.site_key "
    "WHERE l.identity_sub = %s ORDER BY s.sort_order"
)
UPSERT_USER_LINK_SQL: Final = (
    "INSERT INTO user_profile_links (identity_sub, site_key, handle) VALUES (%s, %s, %s) "
    "ON CONFLICT (identity_sub, site_key) DO UPDATE SET handle = EXCLUDED.handle"
)
DELETE_USER_LINK_SQL: Final = "DELETE FROM user_profile_links WHERE identity_sub = %s AND site_key = %s"


def profile_link_url(url_template: str, handle: str) -> str:
    return url_template.replace(HANDLE_PLACEHOLDER, handle)


@dataclass(frozen=True, slots=True)
class ProfileLinkSite:
    site_key: str
    display_name: str
    url_template: str
    sort_order: int


@dataclass(frozen=True, slots=True)
class ProfileLink:
    site_key: str
    display_name: str
    handle: str
    url: str


class ProfileLinkRepository:
    def __init__(self, pool: AsyncConnectionPool) -> None:
        self._pool = pool

    async def list_sites(self) -> list[ProfileLinkSite]:
        async with self._pool.connection() as conn, conn.cursor() as cur:
            await cur.execute(LIST_LINK_SITES_SQL)
            rows = await cur.fetchall()
        return [
            ProfileLinkSite(
                site_key=site_key, display_name=display_name, url_template=url_template, sort_order=sort_order
            )
            for site_key, display_name, url_template, sort_order in rows
        ]

    async def list_for_user(self, sub: str) -> list[ProfileLink]:
        async with self._pool.connection() as conn, conn.cursor() as cur:
            await cur.execute(LIST_USER_LINKS_SQL, (sub,))
            rows = await cur.fetchall()
        return [
            ProfileLink(
                site_key=site_key,
                display_name=display_name,
                handle=handle,
                url=profile_link_url(url_template, handle),
            )
            for site_key, display_name, handle, url_template in rows
        ]

    async def upsert_link(self, sub: str, site_key: str, handle: str) -> None:
        async with self._pool.connection() as conn, conn.cursor() as cur:
            await cur.execute(UPSERT_USER_LINK_SQL, (sub, site_key, handle))

    async def delete_link(self, sub: str, site_key: str) -> None:
        async with self._pool.connection() as conn, conn.cursor() as cur:
            await cur.execute(DELETE_USER_LINK_SQL, (sub, site_key))
