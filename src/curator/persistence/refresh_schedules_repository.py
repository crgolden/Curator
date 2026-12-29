from __future__ import annotations

from collections.abc import Sequence
from dataclasses import dataclass
from datetime import UTC, datetime, timedelta
from enum import StrEnum
from typing import Any, Final

from psycopg_pool import AsyncConnectionPool


class Cadence(StrEnum):
    DAILY = "daily"
    WEEKLY = "weekly"
    MONTHLY = "monthly"


CADENCE_INTERVALS: Final = {
    Cadence.DAILY: timedelta(days=1),
    Cadence.WEEKLY: timedelta(days=7),
    Cadence.MONTHLY: timedelta(days=30),
}

_SCHEDULE_COLUMNS: Final = (
    "identity_sub, cadence, ps_plus_watch, next_run_at, last_run_at, consecutive_failures, paused_reason"
)
GET_SCHEDULE_SQL: Final = f"SELECT {_SCHEDULE_COLUMNS} FROM user_refresh_schedules WHERE identity_sub = %s"
RESTARTS_A_PAUSED_CHAIN: Final = "consecutive_failures = 0, paused_reason = NULL"
UPSERT_SCHEDULE_SQL: Final = (
    "INSERT INTO user_refresh_schedules "
    "(identity_sub, cadence, ps_plus_watch, next_run_at) VALUES (%s, %s, %s, %s) "
    "ON CONFLICT (identity_sub) DO UPDATE SET "
    "cadence = EXCLUDED.cadence, ps_plus_watch = EXCLUDED.ps_plus_watch, "
    f"next_run_at = EXCLUDED.next_run_at, {RESTARTS_A_PAUSED_CHAIN}, "
    "updated_at = now() "
    f"RETURNING {_SCHEDULE_COLUMNS}"
)
DELETE_SCHEDULE_SQL: Final = "DELETE FROM user_refresh_schedules WHERE identity_sub = %s"


def next_run_after(cadence: Cadence, *, now: datetime | None = None) -> datetime:
    return (now or datetime.now(UTC)) + CADENCE_INTERVALS[cadence]


@dataclass(frozen=True, slots=True)
class RefreshSchedule:
    identity_sub: str
    cadence: Cadence
    ps_plus_watch: bool
    next_run_at: datetime
    last_run_at: datetime | None
    consecutive_failures: int
    paused_reason: str | None


def _to_schedule(row: Sequence[Any]) -> RefreshSchedule:
    identity_sub, cadence, ps_plus_watch, next_run_at, last_run_at, consecutive_failures, paused_reason = row
    return RefreshSchedule(
        identity_sub=str(identity_sub),
        cadence=Cadence(cadence),
        ps_plus_watch=ps_plus_watch,
        next_run_at=next_run_at,
        last_run_at=last_run_at,
        consecutive_failures=consecutive_failures,
        paused_reason=paused_reason,
    )


class RefreshSchedulesRepository:
    def __init__(self, pool: AsyncConnectionPool) -> None:
        self._pool = pool

    async def get(self, sub: str) -> RefreshSchedule | None:
        async with self._pool.connection() as conn, conn.cursor() as cur:
            await cur.execute(GET_SCHEDULE_SQL, (sub,))
            row = await cur.fetchone()
        return _to_schedule(row) if row is not None else None

    async def upsert(
        self, sub: str, *, cadence: Cadence, ps_plus_watch: bool, next_run_at: datetime
    ) -> RefreshSchedule:
        async with self._pool.connection() as conn, conn.cursor() as cur:
            await cur.execute(UPSERT_SCHEDULE_SQL, (sub, cadence, ps_plus_watch, next_run_at))
            row = await cur.fetchone()
        assert row is not None
        return _to_schedule(row)

    async def delete(self, sub: str) -> None:
        async with self._pool.connection() as conn, conn.cursor() as cur:
            await cur.execute(DELETE_SCHEDULE_SQL, (sub,))
