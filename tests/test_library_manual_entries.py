from __future__ import annotations

from curator.library.repository import (
    CLEAR_OTHER_PLATFORMS_SQL,
    DELETE_MANUAL_ENTRY_SQL,
    INSERT_PLATFORMS_SQL,
    MANUAL_ROWS_ONLY,
    OTHER_PLATFORMS_ONLY,
    UPSERT_MANUAL_ENTRY_SQL,
    LibraryRepository,
)
from curator.psn.title_platform import ConsolePlatform
from curator.testing.generated import lowercase_token, new_game_id, new_identity_sub

NO_ROWS_AFFECTED = 0
ONE_ROW_AFFECTED = 1


class FakeCursor:
    def __init__(self, connection):
        self._connection = connection
        self.rowcount = connection.rowcount

    async def execute(self, sql, params=None):
        self._connection.executed.append((sql, params))

    async def fetchone(self):
        return None

    async def fetchall(self):
        return []

    async def __aenter__(self):
        return self

    async def __aexit__(self, exc_type, exc, tb):
        return False


class FakeConnection:
    def __init__(self, rowcount=NO_ROWS_AFFECTED):
        self.executed: list[tuple[str, tuple | None]] = []
        self.rowcount = rowcount

    def cursor(self):
        return FakeCursor(self)

    async def __aenter__(self):
        return self

    async def __aexit__(self, exc_type, exc, tb):
        return False


class FakePool:
    def __init__(self, rowcount=NO_ROWS_AFFECTED):
        self._rowcount = rowcount
        self.connections: list[FakeConnection] = []

    def connection(self):
        conn = FakeConnection(rowcount=self._rowcount)
        self.connections.append(conn)
        return conn


async def test_manual_entry_is_written_by_the_manual_upsert_with_the_edition_owned():
    sub = new_identity_sub()
    game_id = new_game_id()
    owned_edition = lowercase_token()
    pool = FakePool()
    repository = LibraryRepository(pool)

    await repository.upsert_manual_entry(sub, game_id, platforms=(ConsolePlatform.PS5,), owned_edition=owned_edition)

    assert pool.connections[0].executed == [(UPSERT_MANUAL_ENTRY_SQL, (sub, game_id, owned_edition))]


async def test_manual_entry_cannot_overwrite_a_psn_sourced_row():
    pool = FakePool()
    repository = LibraryRepository(pool)

    await repository.upsert_manual_entry(
        new_identity_sub(), new_game_id(), platforms=(ConsolePlatform.PS4,), owned_edition=None
    )

    sql, _ = pool.connections[0].executed[0]
    assert MANUAL_ROWS_ONLY in sql


async def test_a_declined_manual_upsert_reports_that_it_wrote_nothing():
    pool = FakePool(rowcount=NO_ROWS_AFFECTED)
    repository = LibraryRepository(pool)

    written = await repository.upsert_manual_entry(
        new_identity_sub(), new_game_id(), platforms=(ConsolePlatform.PS4,), owned_edition=None
    )

    assert written is False
    assert [sql for sql, _params in pool.connections[0].executed] == [UPSERT_MANUAL_ENTRY_SQL]


async def test_a_written_manual_upsert_reports_success_and_reconciles_platforms():
    pool = FakePool(rowcount=ONE_ROW_AFFECTED)
    repository = LibraryRepository(pool)

    written = await repository.upsert_manual_entry(
        new_identity_sub(), new_game_id(), platforms=(ConsolePlatform.PS4,), owned_edition=None
    )

    assert written is True
    assert [sql for sql, _params in pool.connections[0].executed] == [
        UPSERT_MANUAL_ENTRY_SQL,
        CLEAR_OTHER_PLATFORMS_SQL,
        INSERT_PLATFORMS_SQL,
    ]


async def test_a_platform_is_recorded_only_in_the_platforms_table():
    sub = new_identity_sub()
    game_id = new_game_id()
    pool = FakePool(rowcount=ONE_ROW_AFFECTED)
    repository = LibraryRepository(pool)

    await repository.upsert_manual_entry(sub, game_id, platforms=(ConsolePlatform.PS3,), owned_edition=None)

    assert pool.connections[0].executed == [
        (UPSERT_MANUAL_ENTRY_SQL, (sub, game_id, None)),
        (CLEAR_OTHER_PLATFORMS_SQL, (sub, game_id, [ConsolePlatform.PS3])),
        (INSERT_PLATFORMS_SQL, (sub, game_id, [ConsolePlatform.PS3])),
    ]


async def test_platform_rows_are_replaced_not_unioned():
    sub = new_identity_sub()
    game_id = new_game_id()
    pool = FakePool(rowcount=ONE_ROW_AFFECTED)
    repository = LibraryRepository(pool)

    await repository.upsert_manual_entry(
        sub, game_id, platforms=(ConsolePlatform.PS5, ConsolePlatform.PS4, ConsolePlatform.PS5), owned_edition=None
    )

    delete_sql, delete_params = pool.connections[0].executed[1]
    assert OTHER_PLATFORMS_ONLY in delete_sql
    assert delete_params == (sub, game_id, [ConsolePlatform.PS5, ConsolePlatform.PS4])


async def test_platform_rows_are_left_alone_when_the_upsert_matched_no_row():
    pool = FakePool(rowcount=NO_ROWS_AFFECTED)
    repository = LibraryRepository(pool)

    await repository.upsert_manual_entry(
        new_identity_sub(), new_game_id(), platforms=(ConsolePlatform.PS5,), owned_edition=None
    )

    assert [sql for sql, _params in pool.connections[0].executed] == [UPSERT_MANUAL_ENTRY_SQL]


async def test_deleting_a_manual_entry_cannot_touch_a_psn_row():
    sub = new_identity_sub()
    game_id = new_game_id()
    pool = FakePool(rowcount=ONE_ROW_AFFECTED)
    repository = LibraryRepository(pool)

    removed = await repository.delete_manual_entry(sub, game_id)

    assert removed is True
    assert pool.connections[0].executed == [(DELETE_MANUAL_ENTRY_SQL, (sub, game_id))]
    assert MANUAL_ROWS_ONLY in DELETE_MANUAL_ENTRY_SQL


async def test_deleting_a_game_with_no_manual_entry_reports_false():
    pool = FakePool(rowcount=NO_ROWS_AFFECTED)
    repository = LibraryRepository(pool)

    assert await repository.delete_manual_entry(new_identity_sub(), new_game_id()) is False
