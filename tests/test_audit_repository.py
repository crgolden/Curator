from __future__ import annotations

from typing import Self, cast

import pytest
from psycopg_pool import AsyncConnectionPool

from curator.audit.repository import (
    ACTION_LINK_REVERIFIED,
    BEGIN_ACTION_SQL,
    COUNT_ATTEMPTS_SQL,
    FINISH_ACTION_SQL,
    LOG_ACTION_SQL,
    NO_LOG_ID_MESSAGE,
    NOT_STARTED_MESSAGE,
    OUTCOME_COMPLETED,
    OUTCOME_FAILED,
    OUTCOME_STARTED,
    PSN_MUTATION_ACTIONS,
    PURGE_ACTIONS_SQL,
    USER_ACTIONS_SQL,
    AccountActionLogEntry,
    AccountActionLogRepository,
)
from curator.testing.generated import lowercase_token, new_identity_sub, new_positive_count, new_run_id, new_utc_instant

NO_ROWS_AFFECTED = 0
ONE_ROW_AFFECTED = 1


class FakeCursor:
    def __init__(self, pool: FakePool) -> None:
        self._pool = pool
        self.rowcount = pool.rowcount

    async def execute(self, sql: str, params: tuple[object, ...] | None = None) -> None:
        self._pool.executed.append((sql, params))

    async def fetchone(self) -> tuple[object, ...] | None:
        return next(iter(self._pool.rows), None)

    async def fetchall(self) -> list[tuple[object, ...]]:
        return self._pool.rows

    async def __aenter__(self) -> Self:
        return self

    async def __aexit__(self, exc_type: object, exc: object, tb: object) -> None:
        return None


class FakeConnection:
    def __init__(self, pool: FakePool) -> None:
        self._pool = pool

    def cursor(self) -> FakeCursor:
        return FakeCursor(self._pool)

    async def __aenter__(self) -> Self:
        return self

    async def __aexit__(self, exc_type: object, exc: object, tb: object) -> None:
        return None


class FakePool:
    def __init__(self, *rows: tuple[object, ...], rowcount: int = NO_ROWS_AFFECTED) -> None:
        self.rows = list(rows)
        self.rowcount = rowcount
        self.executed: list[tuple[str, tuple[object, ...] | None]] = []

    def connection(self) -> FakeConnection:
        return FakeConnection(self)


def _repository(pool: FakePool) -> AccountActionLogRepository:
    return AccountActionLogRepository(cast(AsyncConnectionPool, pool))


async def test_log_inserts_the_action() -> None:
    pool = FakePool()
    identity_sub = new_identity_sub()
    detail = lowercase_token()

    await _repository(pool).log(identity_sub, ACTION_LINK_REVERIFIED, detail)

    assert pool.executed == [(LOG_ACTION_SQL, (identity_sub, ACTION_LINK_REVERIFIED, detail))]


async def test_begin_inserts_a_started_row_and_returns_its_id() -> None:
    log_id = new_run_id()
    pool = FakePool((log_id,))
    identity_sub = new_identity_sub()

    begun = await _repository(pool).begin(identity_sub, ACTION_LINK_REVERIFIED)

    assert begun == log_id
    assert pool.executed == [(BEGIN_ACTION_SQL, (identity_sub, ACTION_LINK_REVERIFIED, None, OUTCOME_STARTED))]


async def test_begin_raises_when_the_insert_returns_no_id() -> None:
    repository = _repository(FakePool())
    identity_sub = new_identity_sub()

    with pytest.raises(RuntimeError) as refused:
        await repository.begin(identity_sub, ACTION_LINK_REVERIFIED)

    assert str(refused.value) == NO_LOG_ID_MESSAGE.format(ACTION_LINK_REVERIFIED)


async def test_finish_records_the_outcome_on_the_started_row_only() -> None:
    pool = FakePool(rowcount=ONE_ROW_AFFECTED)
    log_id = new_run_id()
    detail = lowercase_token()

    await _repository(pool).finish(log_id, OUTCOME_COMPLETED, detail)

    assert pool.executed == [(FINISH_ACTION_SQL, (OUTCOME_COMPLETED, detail, log_id, OUTCOME_STARTED))]


async def test_finish_raises_when_no_started_row_carries_the_id() -> None:
    repository = _repository(FakePool(rowcount=NO_ROWS_AFFECTED))
    log_id = new_run_id()

    with pytest.raises(RuntimeError) as refused:
        await repository.finish(log_id, OUTCOME_COMPLETED)

    assert str(refused.value) == NOT_STARTED_MESSAGE.format(log_id)


async def test_list_for_user_returns_every_entry() -> None:
    entry = AccountActionLogEntry(
        log_id=new_run_id(),
        identity_sub=new_identity_sub(),
        action=ACTION_LINK_REVERIFIED,
        detail=lowercase_token(),
        occurred_at=new_utc_instant(),
        outcome=OUTCOME_COMPLETED,
    )
    pool = FakePool((entry.log_id, entry.identity_sub, entry.action, entry.detail, entry.occurred_at, entry.outcome))

    listed = await _repository(pool).list_for_user(entry.identity_sub)

    assert listed == [entry]
    assert pool.executed == [(USER_ACTIONS_SQL, (entry.identity_sub,))]


async def test_count_since_leaves_out_failed_attempts() -> None:
    attempts = new_positive_count()
    pool = FakePool((attempts,))
    identity_sub = new_identity_sub()
    since = new_utc_instant()

    counted = await _repository(pool).count_since(identity_sub, PSN_MUTATION_ACTIONS, since)

    assert counted == attempts
    assert pool.executed == [(COUNT_ATTEMPTS_SQL, (identity_sub, list(PSN_MUTATION_ACTIONS), since, OUTCOME_FAILED))]


async def test_purge_older_than_reports_how_many_rows_it_deleted() -> None:
    deleted = new_positive_count()
    pool = FakePool(rowcount=deleted)
    cutoff = new_utc_instant()

    purged = await _repository(pool).purge_older_than(cutoff)

    assert purged == deleted
    assert pool.executed == [(PURGE_ACTIONS_SQL, (cutoff,))]
