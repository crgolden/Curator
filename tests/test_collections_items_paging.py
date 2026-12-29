from __future__ import annotations

import random

import pytest

from curator.collections.repository import (
    _ITEM_SORT_COLUMNS,
    COUNT_DEFINITION_ITEMS_PREFIX,
    ITEM_ORDER,
    OWNER_ENTRY_MATCH,
    RANK_TIEBREAK,
    REMOVE_DEFINITION_ITEM_SQL,
    CollectionItemSortField,
    CollectionsRepository,
)
from curator.page_sql import (
    GENRE_CONDITION,
    PAGE_WINDOW,
    SEARCH_PATTERN,
    TITLE_SEARCH_CONDITION,
    UNRESOLVED_LAST,
)
from curator.query_params import SQL_ORDER, SortDirection
from curator.testing.generated import (
    lowercase_token,
    new_cover_image_url,
    new_definition_id,
    new_game_id,
    new_game_title,
    new_genre_name,
    new_positive_count,
    new_psn_rating,
    new_review_score,
)

NO_ROWS_AFFECTED = 0


class FakeCursor:
    def __init__(self, connection):
        self._connection = connection
        self.rowcount = connection.rowcount

    async def execute(self, sql, params=None):
        self._connection.executed.append((sql, params))

    async def fetchone(self):
        return next(self._connection.fetchone_results, None)

    async def fetchall(self):
        return next(self._connection.fetchall_results, [])

    async def __aenter__(self):
        return self

    async def __aexit__(self, exc_type, exc, tb):
        return False


class FakeConnection:
    def __init__(self, fetchone_results, fetchall_results, rowcount):
        self.executed: list[tuple[str, tuple | None]] = []
        self.fetchone_results = iter(fetchone_results)
        self.fetchall_results = iter(fetchall_results)
        self.rowcount = rowcount

    def cursor(self):
        return FakeCursor(self)

    async def __aenter__(self):
        return self

    async def __aexit__(self, exc_type, exc, tb):
        return False


class FakePool:
    def __init__(self, fetchone_results=(), fetchall_results=(), rowcount=NO_ROWS_AFFECTED):
        self._fetchone_results = fetchone_results
        self._fetchall_results = fetchall_results
        self._rowcount = rowcount
        self.connections: list[FakeConnection] = []

    def connection(self):
        conn = FakeConnection(self._fetchone_results, self._fetchall_results, self._rowcount)
        self.connections.append(conn)
        return conn


def _item_row(title):
    return (
        new_game_id(),
        new_positive_count(),
        title,
        lowercase_token(),
        new_genre_name(),
        lowercase_token(),
        new_review_score(),
        new_review_score(),
        new_psn_rating(),
        new_cover_image_url(),
        True,
        None,
    )


def _pool_returning(rows, total):
    return FakePool(fetchone_results=[(total,)], fetchall_results=[rows])


def _empty_page_pool():
    return _pool_returning([], new_positive_count())


def _any_sort():
    return random.choice(list(CollectionItemSortField))


def _order_by(sort, direction=SortDirection.ASC):
    return ITEM_ORDER.format(sort_column=_ITEM_SORT_COLUMNS[sort], direction=SQL_ORDER[direction])


async def test_returns_page_and_total_separately():
    title = new_game_title()
    rows = [_item_row(title)]
    expected_total = len(rows) + new_positive_count()
    pool = _pool_returning(rows, total=expected_total)
    repository = CollectionsRepository(pool)

    items, total = await repository.list_definition_items_page(new_definition_id())

    assert total == expected_total
    assert [(item.title, item.owner_has_access) for item in items] == [(title, True)]


async def test_counts_the_filtered_set_not_the_whole_collection():
    definition_id = new_definition_id()
    search = lowercase_token()
    genre = new_genre_name()
    pool = _empty_page_pool()
    repository = CollectionsRepository(pool)

    await repository.list_definition_items_page(definition_id, search=search, genre=genre)

    count_sql, count_params = pool.connections[0].executed[0]
    assert count_sql.startswith(COUNT_DEFINITION_ITEMS_PREFIX)
    assert TITLE_SEARCH_CONDITION in count_sql
    assert GENRE_CONDITION in count_sql
    assert count_params == (definition_id, SEARCH_PATTERN.format(search), genre)


async def test_defaults_to_rank_order_so_the_unpaged_route_is_unchanged():
    pool = _empty_page_pool()
    repository = CollectionsRepository(pool)

    await repository.list_definition_items_page(new_definition_id())

    page_sql, _ = pool.connections[0].executed[1]
    assert _order_by(CollectionItemSortField.RANK) in page_sql


def test_the_sort_allow_list_covers_exactly_the_declared_sort_fields():
    assert set(_ITEM_SORT_COLUMNS) == set(CollectionItemSortField)


@pytest.mark.parametrize("sort", list(CollectionItemSortField))
async def test_every_sort_field_resolves_to_its_allow_listed_column(sort):
    pool = _empty_page_pool()
    repository = CollectionsRepository(pool)

    await repository.list_definition_items_page(new_definition_id(), sort=sort)

    page_sql, _ = pool.connections[0].executed[1]
    assert _order_by(sort) in page_sql


async def test_unknown_sort_field_raises_rather_than_reaching_the_sql():
    pool = _empty_page_pool()
    repository = CollectionsRepository(pool)

    with pytest.raises(KeyError):
        await repository.list_definition_items_page(new_definition_id(), sort=lowercase_token())

    assert pool.connections == []


@pytest.mark.parametrize("direction", list(SortDirection))
async def test_unresolved_scores_sort_last_in_both_directions(direction):
    sort = _any_sort()
    pool = _empty_page_pool()
    repository = CollectionsRepository(pool)

    await repository.list_definition_items_page(new_definition_id(), sort=sort, sort_dir=direction)

    page_sql, _ = pool.connections[0].executed[1]
    assert _order_by(sort, direction) + UNRESOLVED_LAST in page_sql


@pytest.mark.parametrize("direction", list(SortDirection))
async def test_every_sort_carries_a_deterministic_tiebreak(direction):
    pool = _empty_page_pool()
    repository = CollectionsRepository(pool)

    await repository.list_definition_items_page(new_definition_id(), sort=_any_sort(), sort_dir=direction)

    page_sql, _ = pool.connections[0].executed[1]
    assert page_sql.rstrip().endswith(PAGE_WINDOW)
    assert RANK_TIEBREAK in page_sql


async def test_unknown_sort_direction_raises_rather_than_reaching_the_sql():
    pool = _empty_page_pool()
    repository = CollectionsRepository(pool)

    with pytest.raises(KeyError):
        await repository.list_definition_items_page(new_definition_id(), sort_dir=lowercase_token())

    assert pool.connections == []


async def test_limit_and_offset_are_the_last_two_parameters():
    definition_id = new_definition_id()
    search = lowercase_token()
    limit = new_positive_count()
    offset = limit + new_positive_count()
    pool = _empty_page_pool()
    repository = CollectionsRepository(pool)

    await repository.list_definition_items_page(definition_id, search=search, limit=limit, offset=offset)

    _, page_params = pool.connections[0].executed[1]
    assert page_params == (definition_id, SEARCH_PATTERN.format(search), limit, offset)


async def test_removal_runs_only_the_one_row_delete_and_never_rewrites_the_membership():
    definition_id = new_definition_id()
    game_id = new_game_id()
    pool = FakePool(rowcount=new_positive_count())
    repository = CollectionsRepository(pool)

    removed = await repository.remove_definition_item(definition_id, game_id)

    assert removed is True
    assert pool.connections[0].executed == [(REMOVE_DEFINITION_ITEM_SQL, (definition_id, game_id))]


async def test_removal_reports_false_when_the_game_was_not_a_member():
    pool = FakePool()
    repository = CollectionsRepository(pool)

    assert await repository.remove_definition_item(new_definition_id(), new_game_id()) is False


async def test_page_query_is_not_scoped_to_a_viewer():
    pool = _empty_page_pool()
    repository = CollectionsRepository(pool)

    await repository.list_definition_items_page(new_definition_id())

    assert [sql for sql, _ in pool.connections[0].executed if OWNER_ENTRY_MATCH not in sql] == []
