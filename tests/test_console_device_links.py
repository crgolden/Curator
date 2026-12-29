from __future__ import annotations

from curator.collections.repository import (
    CLEAR_CONSOLE_DEVICE_LINKS_SQL,
    INSERT_CONSOLE_DEVICE_LINK_SQL,
    LIST_CONSOLE_DEVICE_LINKS_SQL,
    UNLINK_CONSOLE_DEVICE_SQL,
    CollectionsRepository,
)
from curator.testing.generated import new_console_id, new_device_id, new_identity_sub, new_positive_count

NO_ROWS_AFFECTED = 0


class FakeCursor:
    def __init__(self, connection):
        self._connection = connection
        self.rowcount = connection.rowcount

    async def execute(self, sql, params=None):
        self._connection.executed.append((sql, params))

    async def fetchall(self):
        return next(self._connection.fetchall_results, [])

    async def __aenter__(self):
        return self

    async def __aexit__(self, exc_type, exc, tb):
        return False


class FakeConnection:
    def __init__(self, fetchall_results, rowcount):
        self.executed: list[tuple[str, tuple | None]] = []
        self.fetchall_results = iter(fetchall_results)
        self.rowcount = rowcount

    def cursor(self):
        return FakeCursor(self)

    async def __aenter__(self):
        return self

    async def __aexit__(self, exc_type, exc, tb):
        return False


class FakePool:
    def __init__(self, fetchall_results=(), rowcount=NO_ROWS_AFFECTED):
        self._fetchall_results = fetchall_results
        self._rowcount = rowcount
        self.connections: list[FakeConnection] = []

    def connection(self):
        conn = FakeConnection(self._fetchall_results, self._rowcount)
        self.connections.append(conn)
        return conn


async def test_links_are_returned_keyed_by_device_for_annotating_a_device_list():
    identity_sub = new_identity_sub()
    stored_links = {new_device_id(): new_console_id(), new_device_id(): new_console_id()}
    pool = FakePool(fetchall_results=[list(stored_links.items())])

    links = await CollectionsRepository(pool).list_console_device_links(identity_sub)

    (connection,) = pool.connections
    assert links == stored_links
    assert connection.executed == [(LIST_CONSOLE_DEVICE_LINKS_SQL, (identity_sub,))]


async def test_linking_clears_both_sides_before_inserting_on_the_same_connection():
    link = (new_identity_sub(), new_console_id(), new_device_id())
    pool = FakePool()

    await CollectionsRepository(pool).link_console_device(*link)

    (connection,) = pool.connections
    assert connection.executed == [(CLEAR_CONSOLE_DEVICE_LINKS_SQL, link), (INSERT_CONSOLE_DEVICE_LINK_SQL, link)]


async def test_unlinking_is_scoped_to_the_caller_and_reports_whether_a_link_existed():
    identity_sub, console_id = new_identity_sub(), new_console_id()
    pool = FakePool(rowcount=new_positive_count())

    assert await CollectionsRepository(pool).unlink_console_device(identity_sub, console_id) is True
    (connection,) = pool.connections
    assert connection.executed == [(UNLINK_CONSOLE_DEVICE_SQL, (identity_sub, console_id))]


async def test_unlinking_a_console_with_no_link_reports_false():
    assert await CollectionsRepository(FakePool()).unlink_console_device(new_identity_sub(), new_console_id()) is False
