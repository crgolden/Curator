from __future__ import annotations

from dataclasses import dataclass
from datetime import datetime
from typing import Any, Final

from psycopg_pool import AsyncConnectionPool

JOB_KIND_LIBRARY_REFRESH: Final = "library_refresh"
JOB_KIND_ENRICHMENT: Final = "enrichment"

JOB_STATUS_RUNNING: Final = "running"
JOB_STATUS_SUCCEEDED: Final = "succeeded"
JOB_STATUS_FAILED: Final = "failed"
JOB_STATUS_CANCELLED: Final = "cancelled"

TERMINAL_STATUSES: Final[tuple[str, ...]] = (JOB_STATUS_SUCCEEDED, JOB_STATUS_FAILED, JOB_STATUS_CANCELLED)
NOT_TERMINAL_SQL: Final = "status <> ALL(%s)"
NEWEST_FIRST_SQL: Final = "ORDER BY created_at DESC LIMIT 1"

SELECT_RUN_SQL: Final = (
    "SELECT run_id, kind, identity_sub, status, error, result_summary, updated_at, lease_expires_at FROM job_runs"
)
STAND_DOWN_RUN_SQL: Final = (
    "UPDATE job_runs SET status = %s, error = %s, updated_at = now(), lease_expires_at = NULL WHERE run_id = %s"
)
INSERT_RUN_SQL: Final = "INSERT INTO job_runs (run_id, kind, identity_sub) VALUES (%s, %s, %s)"
CANCEL_RUN_SQL: Final = f"{STAND_DOWN_RUN_SQL} AND {NOT_TERMINAL_SQL}"
RUN_BY_ID_SQL: Final = f"{SELECT_RUN_SQL} WHERE run_id = %s"
ACTIVE_RUN_SQL: Final = (
    f"{SELECT_RUN_SQL} WHERE identity_sub = %s AND kind = %s AND {NOT_TERMINAL_SQL} {NEWEST_FIRST_SQL}"
)
ACTIVE_GLOBAL_RUN_SQL: Final = (
    f"{SELECT_RUN_SQL} WHERE identity_sub IS NULL AND kind = %s AND {NOT_TERMINAL_SQL} {NEWEST_FIRST_SQL}"
)
LATEST_RUN_BY_KIND_SQL: Final = f"{SELECT_RUN_SQL} WHERE kind = %s {NEWEST_FIRST_SQL}"


@dataclass(frozen=True, slots=True)
class JobRun:
    run_id: str
    kind: str
    identity_sub: str | None
    status: str
    error: str | None
    result_summary: dict[str, Any] | None
    updated_at: datetime
    lease_expires_at: datetime | None = None


class JobRunsRepository:
    def __init__(self, pool: AsyncConnectionPool) -> None:
        self._pool = pool

    async def create(self, run_id: str, kind: str, identity_sub: str | None = None) -> None:
        async with self._pool.connection() as conn, conn.cursor() as cur:
            await cur.execute(INSERT_RUN_SQL, (run_id, kind, identity_sub))

    async def mark_failed(self, run_id: str, error: str) -> None:
        async with self._pool.connection() as conn, conn.cursor() as cur:
            await cur.execute(STAND_DOWN_RUN_SQL, (JOB_STATUS_FAILED, error, run_id))

    async def get(self, run_id: str) -> JobRun | None:
        async with self._pool.connection() as conn, conn.cursor() as cur:
            await cur.execute(RUN_BY_ID_SQL, (run_id,))
            row = await cur.fetchone()
        return self._row_to_job_run(row) if row is not None else None

    async def cancel(self, run_id: str, reason: str) -> bool:
        async with self._pool.connection() as conn, conn.cursor() as cur:
            await cur.execute(CANCEL_RUN_SQL, (JOB_STATUS_CANCELLED, reason, run_id, list(TERMINAL_STATUSES)))
            return bool(cur.rowcount)

    async def find_active_run(self, identity_sub: str, kind: str) -> JobRun | None:
        async with self._pool.connection() as conn, conn.cursor() as cur:
            await cur.execute(ACTIVE_RUN_SQL, (identity_sub, kind, list(TERMINAL_STATUSES)))
            row = await cur.fetchone()
        return self._row_to_job_run(row) if row is not None else None

    async def find_active_global_run(self, kind: str) -> JobRun | None:
        async with self._pool.connection() as conn, conn.cursor() as cur:
            await cur.execute(ACTIVE_GLOBAL_RUN_SQL, (kind, list(TERMINAL_STATUSES)))
            row = await cur.fetchone()
        return self._row_to_job_run(row) if row is not None else None

    async def get_latest_by_kind(self, kind: str) -> JobRun | None:
        async with self._pool.connection() as conn, conn.cursor() as cur:
            await cur.execute(LATEST_RUN_BY_KIND_SQL, (kind,))
            row = await cur.fetchone()
        return self._row_to_job_run(row) if row is not None else None

    @staticmethod
    def _row_to_job_run(row: tuple[Any, ...]) -> JobRun:
        run_id, kind, identity_sub, status, error, result_summary, updated_at, lease_expires_at = row
        return JobRun(
            run_id=str(run_id),
            kind=kind,
            identity_sub=str(identity_sub) if identity_sub is not None else None,
            status=status,
            error=error,
            result_summary=result_summary,
            updated_at=updated_at,
            lease_expires_at=lease_expires_at,
        )
