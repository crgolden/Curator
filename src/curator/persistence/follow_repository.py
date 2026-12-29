from __future__ import annotations

from dataclasses import dataclass
from datetime import datetime
from typing import Final

from psycopg_pool import AsyncConnectionPool

from curator.page_sql import PAGE_WINDOW
from curator.query_params import NO_OFFSET

NEWEST_FIRST: Final = "ORDER BY created_at DESC"

FOLLOW_SQL: Final = (
    "INSERT INTO follows (follower_sub, followed_sub) VALUES (%s, %s) "
    "ON CONFLICT (follower_sub, followed_sub) DO NOTHING"
)
UNFOLLOW_SQL: Final = "DELETE FROM follows WHERE follower_sub = %s AND followed_sub = %s"
IS_FOLLOWING_SQL: Final = "SELECT 1 FROM follows WHERE follower_sub = %s AND followed_sub = %s"
COUNT_FOLLOWERS_SQL: Final = "SELECT count(*) FROM follows WHERE followed_sub = %s"
COUNT_FOLLOWING_SQL: Final = "SELECT count(*) FROM follows WHERE follower_sub = %s"
LIST_FOLLOWERS_SQL: Final = (
    f"SELECT follower_sub, created_at FROM follows WHERE followed_sub = %s {NEWEST_FIRST} {PAGE_WINDOW}"
)
LIST_FOLLOWING_SQL: Final = (
    f"SELECT followed_sub, created_at FROM follows WHERE follower_sub = %s {NEWEST_FIRST} {PAGE_WINDOW}"
)


@dataclass(frozen=True, slots=True)
class FollowEdge:
    sub: str
    followed_at: datetime


class FollowRepository:
    def __init__(self, pool: AsyncConnectionPool) -> None:
        self._pool = pool

    async def follow(self, follower_sub: str, followed_sub: str) -> None:
        async with self._pool.connection() as conn, conn.cursor() as cur:
            await cur.execute(FOLLOW_SQL, (follower_sub, followed_sub))

    async def unfollow(self, follower_sub: str, followed_sub: str) -> bool:
        async with self._pool.connection() as conn, conn.cursor() as cur:
            await cur.execute(UNFOLLOW_SQL, (follower_sub, followed_sub))
            return bool(cur.rowcount)

    async def is_following(self, follower_sub: str, followed_sub: str) -> bool:
        async with self._pool.connection() as conn, conn.cursor() as cur:
            await cur.execute(IS_FOLLOWING_SQL, (follower_sub, followed_sub))
            row = await cur.fetchone()
        return row is not None

    async def _count(self, sql: str, sub: str) -> int:
        async with self._pool.connection() as conn, conn.cursor() as cur:
            await cur.execute(sql, (sub,))
            row = await cur.fetchone()
        return int(row[0]) if row is not None else 0

    async def follower_count(self, sub: str) -> int:
        return await self._count(COUNT_FOLLOWERS_SQL, sub)

    async def following_count(self, sub: str) -> int:
        return await self._count(COUNT_FOLLOWING_SQL, sub)

    async def _edges(self, sql: str, sub: str, limit: int, offset: int) -> list[FollowEdge]:
        async with self._pool.connection() as conn, conn.cursor() as cur:
            await cur.execute(sql, (sub, limit, offset))
            rows = await cur.fetchall()
        return [FollowEdge(sub=str(other_sub), followed_at=followed_at) for other_sub, followed_at in rows]

    async def list_followers(self, sub: str, *, limit: int, offset: int = NO_OFFSET) -> list[FollowEdge]:
        return await self._edges(LIST_FOLLOWERS_SQL, sub, limit, offset)

    async def list_following(self, sub: str, *, limit: int, offset: int = NO_OFFSET) -> list[FollowEdge]:
        return await self._edges(LIST_FOLLOWING_SQL, sub, limit, offset)
