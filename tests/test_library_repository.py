from __future__ import annotations

import pytest

from curator.catalog.cover_art import SQUARE_COVER_ART_SQL
from curator.library.repository import (
    _OWNED_PLATFORMS_SQL,
    _SORT_COLUMNS,
    CLEAR_TROPHY_PROGRESS_SQL,
    DEFAULT_PAGE_LIMIT,
    ENTRY_ORDER,
    HAS_TROPHY_PROGRESS_SQL,
    HIDDEN_CONDITION,
    HIDDEN_CONDITIONS,
    HIDDEN_REASON,
    HIDE_ENTRY_SQL,
    HOLDS_ENTRY_SQL,
    LIBRARY_SOURCE_PSN,
    LIST_GENRES_SQL,
    PLATFORM_ORDER,
    PSN_ENRICHED_SQL,
    UNHIDE_ENTRY_SQL,
    UPSERT_MANUAL_ENTRY_SQL,
    HiddenFilter,
    LibraryRepository,
    LibrarySortField,
    TrophyMatch,
)
from curator.page_sql import GENRE_CONDITION, SEARCH_PATTERN, TITLE_SEARCH_CONDITION
from curator.psn.title_platform import ConsolePlatform
from curator.query_params import NO_OFFSET, SQL_ORDER, SortDirection
from curator.testing.generated import (
    lowercase_token,
    new_cover_image_url,
    new_game_id,
    new_game_title,
    new_genre_name,
    new_identity_sub,
    new_np_communication_id,
    new_percent_completed,
    new_positive_count,
    new_psn_rating,
    new_review_score,
    new_store_product_id,
    new_utc_instant,
)

NO_ROWS_AFFECTED = 0
NO_ENTRIES = 0


class FakeCursor:
    def __init__(self, connection):
        self._connection = connection
        self.rowcount = connection.rowcount

    async def execute(self, sql, params=None):
        self._connection.executed.append((sql, params))

    async def fetchall(self):
        return next(self._connection.fetchall_results, [])

    async def fetchone(self):
        return next(self._connection.fetchone_results, None)

    async def __aenter__(self):
        return self

    async def __aexit__(self, exc_type, exc, tb):
        return False


class FakeConnection:
    def __init__(self, fetchall_results=None, fetchone_results=None, rowcount=NO_ROWS_AFFECTED):
        self.executed: list[tuple[str, tuple | None]] = []
        self.fetchall_results = iter(fetchall_results or [])
        self.fetchone_results = iter(fetchone_results or [])
        self.rowcount = rowcount

    def cursor(self):
        return FakeCursor(self)

    async def __aenter__(self):
        return self

    async def __aexit__(self, exc_type, exc, tb):
        return False


class FakePool:
    def __init__(self, fetchall_results=None, fetchone_results=None, rowcount=NO_ROWS_AFFECTED):
        self._fetchall_results = fetchall_results or []
        self._fetchone_results = fetchone_results or []
        self._rowcount = rowcount
        self.connections: list[FakeConnection] = []

    def connection(self):
        conn = FakeConnection(
            fetchall_results=list(self._fetchall_results),
            fetchone_results=list(self._fetchone_results),
            rowcount=self._rowcount,
        )
        self.connections.append(conn)
        return conn


async def test_upsert_manual_entry_records_platforms_only_when_a_row_was_written():
    pool = FakePool(rowcount=NO_ROWS_AFFECTED)
    repo = LibraryRepository(pool)

    await repo.upsert_manual_entry(
        new_identity_sub(), new_game_id(), platforms=(ConsolePlatform.PS5,), owned_edition=None
    )

    executed = pool.connections[0].executed
    assert [sql for sql, _params in executed] == [UPSERT_MANUAL_ENTRY_SQL]


async def test_list_entries_with_enrichment_maps_rows_and_total():
    identity_sub = new_identity_sub()
    expected_total = new_positive_count()
    first_game_id = new_game_id()
    second_game_id = new_game_id()
    genre = new_genre_name()
    rawg_rating = new_review_score()
    opencritic_rating = new_review_score()
    psn_rating = new_psn_rating()
    product_id = new_store_product_id()
    np_communication_id = new_np_communication_id()
    percent_completed = new_percent_completed()
    cover_image_url = new_cover_image_url()
    second_source = lowercase_token()
    pool = FakePool(
        fetchone_results=[(expected_total,)],
        fetchall_results=[
            [
                (
                    first_game_id,
                    new_game_title(),
                    genre,
                    rawg_rating,
                    opencritic_rating,
                    psn_rating,
                    product_id,
                    True,
                    True,
                    False,
                    True,
                    np_communication_id,
                    percent_completed,
                    LIBRARY_SOURCE_PSN,
                    cover_image_url,
                    [ConsolePlatform.PS5, ConsolePlatform.PS4],
                    new_utc_instant(),
                ),
                (
                    second_game_id,
                    new_game_title(),
                    None,
                    None,
                    None,
                    None,
                    None,
                    False,
                    False,
                    True,
                    False,
                    None,
                    None,
                    second_source,
                    None,
                    [],
                    None,
                ),
            ]
        ],
    )
    repo = LibraryRepository(pool)

    games, total = await repo.list_entries_with_enrichment(identity_sub)

    assert total == expected_total
    assert [game.game_id for game in games] == [first_game_id, second_game_id]
    assert games[0].trophy_match == TrophyMatch.MATCHED
    assert games[1].trophy_match == TrophyMatch.NOT_ATTEMPTED
    assert games[0].genre == genre
    assert games[0].rawg_rating == rawg_rating
    assert games[0].opencritic_rating == opencritic_rating
    assert games[0].psn_rating == psn_rating
    assert games[0].psn_product_id == product_id
    assert games[0].rawg_enriched is True
    assert games[0].opencritic_enriched is True
    assert games[0].psn_enriched is False
    assert games[1].psn_enriched is True
    assert games[0].is_active is True
    assert games[0].np_communication_id == np_communication_id

    assert games[0].percent_completed == percent_completed
    assert games[0].cover_image_url == cover_image_url
    assert games[1].percent_completed is None
    assert games[1].genre is None
    assert games[1].cover_image_url is None
    assert games[0].source == LIBRARY_SOURCE_PSN
    assert games[1].source == second_source
    assert games[0].platforms == (ConsolePlatform.PS5, ConsolePlatform.PS4)
    assert games[1].platforms == ()

    assert games[1].is_active is False
    assert games[1].np_communication_id is None


async def test_list_entries_with_enrichment_reports_psn_enriched_from_the_column_not_the_star_rating():
    identity_sub = new_identity_sub()
    game_id = new_game_id()
    title = new_game_title()
    concept_without_a_star_rating = (
        game_id,
        title,
        None,
        None,
        None,
        None,
        None,
        False,
        False,
        True,
        True,
        None,
        None,
        LIBRARY_SOURCE_PSN,
        None,
        None,
        new_utc_instant(),
    )
    pool = FakePool(fetchone_results=[(new_positive_count(),)], fetchall_results=[[concept_without_a_star_rating]])
    repo = LibraryRepository(pool)

    games, _total = await repo.list_entries_with_enrichment(identity_sub)

    select_sql, _ = pool.connections[0].executed[1]
    assert PSN_ENRICHED_SQL in select_sql
    assert games[0].psn_rating is None
    assert games[0].psn_enriched is True
    assert games[0].trophy_match == TrophyMatch.UNMATCHED


async def test_list_entries_leaves_hidden_games_out_by_default():
    pool = FakePool(fetchone_results=[(NO_ENTRIES,)], fetchall_results=[[]])
    repo = LibraryRepository(pool)

    await repo.list_entries_with_enrichment(new_identity_sub())

    count_sql, _ = pool.connections[0].executed[0]
    select_sql, _ = pool.connections[0].executed[1]
    assert HIDDEN_CONDITIONS[HiddenFilter.EXCLUDE] in count_sql
    assert HIDDEN_CONDITIONS[HiddenFilter.EXCLUDE] in select_sql


async def test_list_entries_hidden_only_lists_nothing_but_hidden_games():
    pool = FakePool(fetchone_results=[(NO_ENTRIES,)], fetchall_results=[[]])
    repo = LibraryRepository(pool)

    await repo.list_entries_with_enrichment(new_identity_sub(), hidden=HiddenFilter.ONLY)

    select_sql, _ = pool.connections[0].executed[1]
    assert HIDDEN_CONDITION in select_sql
    assert HIDDEN_CONDITIONS[HiddenFilter.EXCLUDE] not in select_sql


async def test_hiding_a_game_the_caller_holds_writes_a_keyed_exclusion():
    identity_sub, game_id = new_identity_sub(), new_game_id()
    pool = FakePool(fetchone_results=[(new_positive_count(),)])
    repo = LibraryRepository(pool)

    assert await repo.hide_entry(identity_sub, game_id) is True
    assert pool.connections[0].executed == [
        (HOLDS_ENTRY_SQL, (identity_sub, game_id)),
        (HIDE_ENTRY_SQL, (identity_sub, game_id, HIDDEN_REASON, identity_sub)),
    ]


async def test_hiding_a_game_the_caller_does_not_hold_writes_nothing():
    identity_sub, game_id = new_identity_sub(), new_game_id()
    pool = FakePool(fetchone_results=[None])
    repo = LibraryRepository(pool)

    assert await repo.hide_entry(identity_sub, game_id) is False
    assert pool.connections[0].executed == [(HOLDS_ENTRY_SQL, (identity_sub, game_id))]


async def test_unhiding_deletes_the_exclusion():
    identity_sub, game_id = new_identity_sub(), new_game_id()
    pool = FakePool()
    repo = LibraryRepository(pool)

    await repo.unhide_entry(identity_sub, game_id)

    assert pool.connections[0].executed == [(UNHIDE_ENTRY_SQL, (identity_sub, game_id))]


async def test_has_trophy_progress_probes_the_fetched_at_column():
    identity_sub = new_identity_sub()
    pool = FakePool(fetchone_results=[(False,)])
    repo = LibraryRepository(pool)

    assert await repo.has_trophy_progress(identity_sub) is False
    assert pool.connections[0].executed == [(HAS_TROPHY_PROGRESS_SQL, (identity_sub,))]


async def test_list_entries_with_enrichment_builds_search_and_genre_conditions():
    pool = FakePool(fetchone_results=[(NO_ENTRIES,)], fetchall_results=[[]])
    repo = LibraryRepository(pool)

    identity_sub = new_identity_sub()
    search = lowercase_token()
    genre = new_genre_name()

    await repo.list_entries_with_enrichment(identity_sub, search=search, genre=genre)

    count_sql, count_params = pool.connections[0].executed[0]
    assert TITLE_SEARCH_CONDITION in count_sql
    assert GENRE_CONDITION in count_sql
    assert count_params == (identity_sub, SEARCH_PATTERN.format(search), genre)

    select_sql, select_params = pool.connections[0].executed[1]
    assert TITLE_SEARCH_CONDITION in select_sql
    assert select_params == (identity_sub, SEARCH_PATTERN.format(search), genre, DEFAULT_PAGE_LIMIT, NO_OFFSET)


async def test_list_entries_with_enrichment_rejects_unknown_sort_field():
    pool = FakePool(fetchone_results=[(NO_ENTRIES,)], fetchall_results=[[]])
    repo = LibraryRepository(pool)

    with pytest.raises(KeyError):
        await repo.list_entries_with_enrichment(new_identity_sub(), sort=lowercase_token())


def test_the_sort_allow_list_covers_exactly_the_declared_sort_fields():
    assert set(_SORT_COLUMNS) == set(LibrarySortField)


@pytest.mark.parametrize("sort", LibrarySortField)
async def test_list_entries_with_enrichment_orders_by_sort_column_nulls_last(sort):
    pool = FakePool(fetchone_results=[(NO_ENTRIES,)], fetchall_results=[[]])
    repo = LibraryRepository(pool)

    await repo.list_entries_with_enrichment(new_identity_sub(), sort=sort, sort_dir=SortDirection.DESC)

    select_sql, _ = pool.connections[0].executed[1]
    assert ENTRY_ORDER.format(sort_column=_SORT_COLUMNS[sort], direction=SQL_ORDER[SortDirection.DESC]) in select_sql


async def test_list_entries_with_enrichment_reads_platforms_as_a_scalar_subquery():
    pool = FakePool(fetchone_results=[(NO_ENTRIES,)], fetchall_results=[[]])
    repo = LibraryRepository(pool)

    await repo.list_entries_with_enrichment(new_identity_sub())

    count_sql, _ = pool.connections[0].executed[0]
    select_sql, _ = pool.connections[0].executed[1]
    assert _OWNED_PLATFORMS_SQL not in count_sql
    assert _OWNED_PLATFORMS_SQL in select_sql
    assert PLATFORM_ORDER in _OWNED_PLATFORMS_SQL


async def test_list_entries_with_enrichment_defaults_absent_platforms_to_empty():
    row = (
        new_game_id(),
        new_game_title(),
        None,
        None,
        None,
        None,
        None,
        False,
        False,
        False,
        True,
        None,
        None,
        lowercase_token(),
        None,
        None,
        None,
    )
    pool = FakePool(fetchone_results=[(new_positive_count(),)], fetchall_results=[[row]])
    repo = LibraryRepository(pool)

    games, _total = await repo.list_entries_with_enrichment(new_identity_sub())

    assert games[0].platforms == ()


async def test_list_entries_with_enrichment_uses_the_shared_cover_art_expression():
    pool = FakePool(fetchone_results=[(NO_ENTRIES,)], fetchall_results=[[]])
    repo = LibraryRepository(pool)

    await repo.list_entries_with_enrichment(new_identity_sub())

    select_sql, _ = pool.connections[0].executed[1]
    assert SQUARE_COVER_ART_SQL in select_sql


async def test_list_entries_with_enrichment_applies_limit_and_offset():
    pool = FakePool(fetchone_results=[(NO_ENTRIES,)], fetchall_results=[[]])
    repo = LibraryRepository(pool)

    limit = new_positive_count()
    offset = new_positive_count()

    await repo.list_entries_with_enrichment(new_identity_sub(), limit=limit, offset=offset)

    _, select_params = pool.connections[0].executed[1]
    assert select_params is not None
    paging = (limit, offset)
    assert select_params[-len(paging) :] == paging


async def test_list_genres_returns_distinct_sorted_names():
    identity_sub = new_identity_sub()
    first_genre = new_genre_name()
    second_genre = new_genre_name()
    pool = FakePool(fetchall_results=[[(first_genre,), (second_genre,)]])
    repo = LibraryRepository(pool)

    genres = await repo.list_genres(identity_sub)

    assert genres == [first_genre, second_genre]
    assert pool.connections[0].executed == [(LIST_GENRES_SQL, (identity_sub,))]


async def test_list_genres_empty_when_no_rows():
    repo = LibraryRepository(FakePool(fetchall_results=[[]]))

    assert await repo.list_genres(new_identity_sub()) == []


async def test_clear_trophy_progress_runs_the_clearing_statement_for_the_caller_alone():
    pool = FakePool()
    repo = LibraryRepository(pool)

    identity_sub = new_identity_sub()

    await repo.clear_trophy_progress(identity_sub)

    assert pool.connections[0].executed == [(CLEAR_TROPHY_PROGRESS_SQL, (identity_sub,))]
