from __future__ import annotations

from datetime import timedelta

from curator.jobs.repository import (
    ACTIVE_GLOBAL_RUN_SQL,
    ACTIVE_RUN_SQL,
    CANCEL_RUN_SQL,
    INSERT_RUN_SQL,
    JOB_KIND_ENRICHMENT,
    JOB_KIND_LIBRARY_REFRESH,
    JOB_STATUS_CANCELLED,
    JOB_STATUS_FAILED,
    JOB_STATUS_RUNNING,
    JOB_STATUS_SUCCEEDED,
    LATEST_RUN_BY_KIND_SQL,
    RUN_BY_ID_SQL,
    STAND_DOWN_RUN_SQL,
    TERMINAL_STATUSES,
    JobRun,
    JobRunsRepository,
)
from curator.testing.generated import (
    lowercase_token,
    new_identity_sub,
    new_positive_count,
    new_result_summary,
    new_run_id,
    new_utc_instant,
)

NO_ROWS_AFFECTED = 0
ONE_ROW_AFFECTED = 1


class FakeCursor:
    def __init__(self, pool):
        self._pool = pool
        self.rowcount = pool.rowcount

    async def execute(self, sql, params=None):
        self._pool.executed.append((sql, params))

    async def fetchone(self):
        return self._pool.row

    async def __aenter__(self):
        return self

    async def __aexit__(self, exc_type, exc, tb):
        return False


class FakeConnection:
    def __init__(self, pool):
        self._pool = pool

    def cursor(self):
        return FakeCursor(self._pool)

    async def __aenter__(self):
        return self

    async def __aexit__(self, exc_type, exc, tb):
        return False


class FakePool:
    def __init__(self, row=None, rowcount=NO_ROWS_AFFECTED):
        self.row = row
        self.rowcount = rowcount
        self.executed: list[tuple[str, tuple | None]] = []

    def connection(self):
        return FakeConnection(self)


def _row(run: JobRun) -> tuple[object, ...]:
    return (
        run.run_id,
        run.kind,
        run.identity_sub,
        run.status,
        run.error,
        run.result_summary,
        run.updated_at,
        run.lease_expires_at,
    )


def _running_library_refresh(identity_sub: str) -> JobRun:
    updated_at = new_utc_instant()
    return JobRun(
        run_id=new_run_id(),
        kind=JOB_KIND_LIBRARY_REFRESH,
        identity_sub=identity_sub,
        status=JOB_STATUS_RUNNING,
        error=None,
        result_summary=None,
        updated_at=updated_at,
        lease_expires_at=updated_at + timedelta(seconds=new_positive_count()),
    )


async def test_create_inserts_a_row_for_the_user():
    pool = FakePool()
    run_id = new_run_id()
    identity_sub = new_identity_sub()

    await JobRunsRepository(pool).create(run_id, JOB_KIND_LIBRARY_REFRESH, identity_sub)

    assert pool.executed == [(INSERT_RUN_SQL, (run_id, JOB_KIND_LIBRARY_REFRESH, identity_sub))]


async def test_create_defaults_identity_sub_to_none():
    pool = FakePool()
    run_id = new_run_id()

    await JobRunsRepository(pool).create(run_id, JOB_KIND_ENRICHMENT)

    assert pool.executed == [(INSERT_RUN_SQL, (run_id, JOB_KIND_ENRICHMENT, None))]


async def test_mark_failed_stands_the_run_down_with_its_error():
    pool = FakePool()
    run_id = new_run_id()
    error = lowercase_token()

    await JobRunsRepository(pool).mark_failed(run_id, error)

    assert pool.executed == [(STAND_DOWN_RUN_SQL, (JOB_STATUS_FAILED, error, run_id))]


async def test_get_returns_the_run():
    stored = _running_library_refresh(new_identity_sub())
    pool = FakePool(_row(stored))

    run = await JobRunsRepository(pool).get(stored.run_id)

    assert run == stored
    assert pool.executed == [(RUN_BY_ID_SQL, (stored.run_id,))]


async def test_get_returns_the_result_summary():
    stored = JobRun(
        run_id=new_run_id(),
        kind=JOB_KIND_LIBRARY_REFRESH,
        identity_sub=new_identity_sub(),
        status=JOB_STATUS_SUCCEEDED,
        error=None,
        result_summary=new_result_summary(),
        updated_at=new_utc_instant(),
    )

    run = await JobRunsRepository(FakePool(_row(stored))).get(stored.run_id)

    assert run == stored


async def test_get_returns_none_when_not_found():
    assert await JobRunsRepository(FakePool()).get(new_run_id()) is None


async def test_find_active_run_returns_the_users_non_terminal_run():
    identity_sub = new_identity_sub()
    stored = _running_library_refresh(identity_sub)
    pool = FakePool(_row(stored))

    run = await JobRunsRepository(pool).find_active_run(identity_sub, JOB_KIND_LIBRARY_REFRESH)

    assert run == stored
    assert pool.executed == [
        (ACTIVE_RUN_SQL, (identity_sub, JOB_KIND_LIBRARY_REFRESH, list(TERMINAL_STATUSES))),
    ]


async def test_find_active_run_returns_none_when_every_run_is_terminal():
    run = await JobRunsRepository(FakePool()).find_active_run(new_identity_sub(), JOB_KIND_LIBRARY_REFRESH)

    assert run is None


def test_a_cancelled_run_is_terminal():
    assert JOB_STATUS_CANCELLED in TERMINAL_STATUSES


def test_a_running_run_is_not_terminal():
    assert JOB_STATUS_RUNNING not in TERMINAL_STATUSES


async def test_find_active_global_run_excludes_every_terminal_status():
    pool = FakePool()

    run = await JobRunsRepository(pool).find_active_global_run(JOB_KIND_ENRICHMENT)

    assert run is None
    assert pool.executed == [(ACTIVE_GLOBAL_RUN_SQL, (JOB_KIND_ENRICHMENT, list(TERMINAL_STATUSES)))]


async def test_cancel_keeps_the_row_and_records_the_reason():
    pool = FakePool(rowcount=ONE_ROW_AFFECTED)
    run_id = new_run_id()
    reason = lowercase_token()

    cancelled = await JobRunsRepository(pool).cancel(run_id, reason)

    assert cancelled is True
    assert pool.executed == [(CANCEL_RUN_SQL, (JOB_STATUS_CANCELLED, reason, run_id, list(TERMINAL_STATUSES)))]


async def test_cancel_reports_false_when_the_run_had_already_finished():
    cancelled = await JobRunsRepository(FakePool(rowcount=NO_ROWS_AFFECTED)).cancel(new_run_id(), lowercase_token())

    assert cancelled is False


async def test_get_latest_by_kind_returns_the_newest_run():
    stored = JobRun(
        run_id=new_run_id(),
        kind=JOB_KIND_ENRICHMENT,
        identity_sub=None,
        status=JOB_STATUS_SUCCEEDED,
        error=None,
        result_summary=None,
        updated_at=new_utc_instant(),
    )
    pool = FakePool(_row(stored))

    run = await JobRunsRepository(pool).get_latest_by_kind(JOB_KIND_ENRICHMENT)

    assert run == stored
    assert pool.executed == [(LATEST_RUN_BY_KIND_SQL, (JOB_KIND_ENRICHMENT,))]


async def test_get_latest_by_kind_returns_none_when_no_run_of_that_kind_exists():
    assert await JobRunsRepository(FakePool()).get_latest_by_kind(JOB_KIND_ENRICHMENT) is None
