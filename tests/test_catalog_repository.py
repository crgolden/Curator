from __future__ import annotations

import dataclasses

import pytest

from curator.catalog.content_kind import BROWSABLE_KIND_SQL, EVERY_KIND_SQL, CatalogKind, ContentKind
from curator.catalog.cover_art import ENTITLEMENT_ART_SQL, SQUARE_COVER_ART_SQL, STORE_COVER_SQL
from curator.catalog.repository import (
    _CATALOG_SORT_COLUMNS,
    CACHE_STORE_PRODUCT_SQL,
    COUNT_GAMES_SQL,
    DEFAULT_COLLECTIONS_LIMIT,
    DEFAULT_PAGE_LIMIT,
    EDITION_KEYWORDS_SQL,
    FILL_STORE_COVER_SQL,
    FIND_GAME_BY_CONCEPT_AND_TITLE_SQL,
    FIND_GAME_BY_TITLE_SQL,
    FRANCHISE_CONDITION,
    GAME_CACHED_UNDER_PRODUCT_SQL,
    GAME_EXISTS_SQL,
    GAME_LINKED_TO_PRODUCT_SQL,
    GAME_ORDER,
    GAME_UPSERT_ADVISORY_LOCK_CLASS,
    GET_GAME_SQL,
    INSERT_ADMITTED_GAME_SQL,
    INSERT_WALKED_GAME_SQL,
    KEEP_STORED_PAYLOAD,
    KEEP_STORED_PRICE_TIME,
    KIND_CONDITION,
    LATEST_WALKED_PRICE_SQL,
    LINK_STORE_CONCEPT_SQL,
    LIST_ASSIGNED_GENRES_SQL,
    LOCK_TITLE_SQL,
    NAMELESS_STORE_TITLE_MESSAGE,
    NOT_OWNED_CONDITION,
    ONLY_GAME_OF_CONCEPT_SQL,
    OPEN_ENRICHMENT_SQL,
    OWNED_CONDITION,
    PUBLIC_COLLECTIONS_CONTAINING_COUNT_SQL,
    PUBLIC_COLLECTIONS_CONTAINING_SQL,
    RESOLVE_STORE_IDS_SQL,
    SIBLINGS_UNDER_CONCEPT_SQL,
    SIZE_ESTIMATES_SQL,
    TIER_CONDITION,
    TITLE_ID_FOR_GAME_SQL,
    UNKNOWN_KIND_MESSAGE,
    CatalogPrice,
    CatalogRepository,
    CatalogSortField,
    GameSummary,
    PublicCollectionSummary,
)
from curator.catalog.title_normalization import TRADEMARK_SYMBOLS
from curator.page_sql import CONDITION_SEPARATOR, GENRE_CONDITION, SEARCH_PATTERN, TITLE_SEARCH_CONDITION
from curator.psn.store_client import FULL_GAME_CLASSIFICATION, StorePrice, StoreProduct
from curator.psn.title_platform import ConsolePlatform
from curator.query_params import NO_OFFSET, SQL_ORDER, SortDirection
from curator.scoring.size_estimation_service import SizeEstimate
from curator.testing.generated import (
    lowercase_token,
    new_blank,
    new_concept_id,
    new_cover_image_url,
    new_definition_id,
    new_flag,
    new_game_id,
    new_game_title,
    new_genre_name,
    new_identity_sub,
    new_install_size_gb,
    new_non_game_kind,
    new_percent_completed,
    new_positive_count,
    new_price_cents,
    new_ps4_title_id,
    new_ps5_title_id,
    new_psn_rating,
    new_review_score,
    new_share_slug,
    new_store_product_id,
    new_utc_instant,
)
from curator.testing.message_patterns import exactly
from curator.testing.outside_values import FUNCTIONS_WORKER_TITLE_LOCK_CLASS

NO_GAMES = 0
NO_TRANSACTIONS = 0
ONE_TRANSACTION = 1


class FakeCursor:
    def __init__(self, connection):
        self._connection = connection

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


class FakeTransaction:
    def __init__(self, connection):
        self._connection = connection

    async def __aenter__(self):
        self._connection.transactions_opened += 1
        return self

    async def __aexit__(self, exc_type, exc, tb):
        return False


class FakeConnection:
    def __init__(self, fetchone_results, fetchall_results):
        self.executed: list[tuple[str, tuple | None]] = []
        self.fetchone_results = iter(fetchone_results)
        self.fetchall_results = iter(fetchall_results)
        self.transactions_opened = NO_TRANSACTIONS

    def cursor(self):
        return FakeCursor(self)

    def transaction(self):
        return FakeTransaction(self)

    async def __aenter__(self):
        return self

    async def __aexit__(self, exc_type, exc, tb):
        return False


class FakePool:
    def __init__(self, fetchone_results=(), fetchall_results=()):
        self._fetchone_results = fetchone_results
        self._fetchall_results = fetchall_results
        self.connections: list[FakeConnection] = []

    def connection(self):
        conn = FakeConnection(self._fetchone_results, self._fetchall_results)
        self.connections.append(conn)
        return conn

    @property
    def executed(self):
        return [statement for conn in self.connections for statement in conn.executed]

    @property
    def statements(self):
        return [sql for sql, _params in self.executed]


def _browsing_pool():
    return FakePool(fetchone_results=[(NO_GAMES,)])


def _params_of(pool, sql):
    return next(params for executed, params in pool.executed if executed == sql)


def _count_sql(*conditions):
    return COUNT_GAMES_SQL.format(where_clause=CONDITION_SEPARATOR.join(conditions))


def _store_product(**given):
    product = StoreProduct(
        product_id=new_store_product_id(),
        name=new_game_title(),
        platforms=(ConsolePlatform.PS4,),
        np_title_id=new_ps4_title_id(),
        cover_image_url=None,
        classification=FULL_GAME_CLASSIFICATION,
    )
    return dataclasses.replace(product, **given)


def _priced_game() -> GameSummary:
    return GameSummary(
        game_id=new_game_id(),
        canonical_title=new_game_title(),
        franchise=lowercase_token(),
        genre=new_genre_name(),
        aaa_tier=lowercase_token(),
        cover_image_url=new_cover_image_url(),
        store_product_id=new_store_product_id(),
        critical_score=new_review_score(),
        oc_score=new_review_score(),
        psn_rating=new_psn_rating(),
        content_kind=new_non_game_kind(),
        price=CatalogPrice(
            is_free=new_flag(),
            tied_to_subscription=new_flag(),
            base_cents=new_price_cents(),
            discounted_cents=new_price_cents(),
            discount_text=lowercase_token(),
            fetched_at=new_utc_instant(),
        ),
    )


def _row_of(game: GameSummary) -> tuple[object, ...]:
    unwalked = tuple(None for _field in dataclasses.fields(CatalogPrice))
    price = unwalked if game.price is None else dataclasses.astuple(game.price)
    return (
        game.game_id,
        game.canonical_title,
        game.franchise,
        game.genre,
        game.aaa_tier,
        game.cover_image_url,
        game.store_product_id,
        game.critical_score,
        game.oc_score,
        game.psn_rating,
        game.content_kind,
        *price,
    )


async def test_excluding_owned_games_constrains_the_count_the_page_and_the_owned_count():
    excluded_owned = new_positive_count()
    search, owner_sub = lowercase_token(), new_identity_sub()
    pool = FakePool(fetchone_results=[(NO_GAMES,), (excluded_owned,)])

    page = await CatalogRepository(pool).list_games(search=search, exclude_owned_by=owner_sub)

    matching = (BROWSABLE_KIND_SQL, TITLE_SEARCH_CONDITION)
    bound = (SEARCH_PATTERN.format(search), owner_sub)
    count, (page_sql, page_params), owned_count = pool.executed
    assert count == (_count_sql(*matching, NOT_OWNED_CONDITION), bound)
    assert CONDITION_SEPARATOR.join((*matching, NOT_OWNED_CONDITION)) in page_sql
    assert page_params == (*bound, DEFAULT_PAGE_LIMIT, NO_OFFSET)
    assert owned_count == (_count_sql(*matching, OWNED_CONDITION), bound)
    assert page.excluded_owned == excluded_owned


async def test_listing_games_without_an_owner_pays_for_no_ownership_count():
    pool = _browsing_pool()

    page = await CatalogRepository(pool).list_games()

    count_sql, page_sql = pool.statements
    assert count_sql == _count_sql(BROWSABLE_KIND_SQL)
    assert OWNED_CONDITION not in page_sql
    assert page.excluded_owned == NO_GAMES


async def test_every_catalog_filter_binds_its_own_value():
    franchise, genre, aaa_tier = lowercase_token(), new_genre_name(), lowercase_token()
    pool = _browsing_pool()

    await CatalogRepository(pool).list_games(franchise=franchise, genre=genre, aaa_tier=aaa_tier)

    count, _page = pool.executed
    conditions = (BROWSABLE_KIND_SQL, FRANCHISE_CONDITION, GENRE_CONDITION, TIER_CONDITION)
    assert count == (_count_sql(*conditions), (franchise, genre, aaa_tier))


async def test_browsing_every_kind_lifts_the_content_kind_predicate():
    pool = _browsing_pool()

    await CatalogRepository(pool).list_games(kind=CatalogKind.ALL)

    count, _page = pool.executed
    assert count == (_count_sql(EVERY_KIND_SQL), ())


async def test_browsing_games_admits_a_game_nothing_has_classified():
    pool = _browsing_pool()

    await CatalogRepository(pool).list_games(kind=ContentKind.GAME)

    count, _page = pool.executed
    assert count == (_count_sql(BROWSABLE_KIND_SQL), ())


async def test_browsing_one_kind_selects_exactly_that_kind():
    kind = new_non_game_kind()
    pool = _browsing_pool()

    await CatalogRepository(pool).list_games(kind=kind)

    count, _page = pool.executed
    assert count == (_count_sql(KIND_CONDITION), (kind,))


async def test_browsing_an_unknown_kind_is_refused():
    kind = lowercase_token()
    repo = CatalogRepository(FakePool())

    with pytest.raises(ValueError, match=exactly(UNKNOWN_KIND_MESSAGE.format(kind))):
        await repo.list_games(kind=kind)


async def test_browsing_by_price_puts_unpriced_games_last_in_either_direction():
    pool = _browsing_pool()

    await CatalogRepository(pool).list_games(sort=CatalogSortField.PRICE, sort_dir=SortDirection.DESC)

    _count, page_sql = pool.statements
    column = _CATALOG_SORT_COLUMNS[CatalogSortField.PRICE]
    assert GAME_ORDER.format(sort_column=column, direction=SQL_ORDER[SortDirection.DESC]) in page_sql


async def test_browsing_sorts_through_a_closed_allowlist():
    repo = CatalogRepository(FakePool())

    with pytest.raises(KeyError):
        await repo.list_games(sort=lowercase_token())


async def test_browsing_joins_the_most_recently_walked_price_and_the_shared_cover_art():
    pool = _browsing_pool()

    await CatalogRepository(pool).list_games()

    _count, page_sql = pool.statements
    assert LATEST_WALKED_PRICE_SQL in page_sql
    assert SQUARE_COVER_ART_SQL in page_sql


async def test_listing_games_maps_every_column_and_the_total():
    total, priced = new_positive_count(), _priced_game()
    unpriced = dataclasses.replace(_priced_game(), price=None)
    pool = FakePool(fetchone_results=[(total,)], fetchall_results=[[_row_of(priced), _row_of(unpriced)]])

    page = await CatalogRepository(pool).list_games()

    assert (page.games, page.total) == ([priced, unpriced], total)


async def test_getting_a_game_maps_every_column_and_the_callers_own_completion():
    identity_sub = new_identity_sub()
    game = dataclasses.replace(_priced_game(), percent_completed=new_percent_completed())
    pool = FakePool(fetchone_results=[(*_row_of(game), game.percent_completed)])

    found = await CatalogRepository(pool).get_game(game.game_id, identity_sub)

    assert found == game
    assert pool.executed == [(GET_GAME_SQL, (identity_sub, game.game_id))]


async def test_getting_a_game_the_catalog_lacks_finds_nothing():
    assert await CatalogRepository(FakePool()).get_game(new_game_id()) is None


async def test_getting_a_game_uses_the_shared_cover_art_expression():
    assert SQUARE_COVER_ART_SQL in GET_GAME_SQL


async def test_the_shared_cover_expression_prefers_entitlement_art_over_the_store_cover():
    entitlement_art = SQUARE_COVER_ART_SQL.index(ENTITLEMENT_ART_SQL)
    assert entitlement_art < SQUARE_COVER_ART_SQL.index(STORE_COVER_SQL)


async def test_public_collections_containing_a_game_are_listed_and_counted():
    game_id, total = new_game_id(), new_positive_count()
    collection = PublicCollectionSummary(
        definition_id=new_definition_id(),
        name=lowercase_token(),
        share_slug=new_share_slug(),
        item_count=new_positive_count(),
        updated_at=new_utc_instant(),
    )
    pool = FakePool(fetchone_results=[(total,)], fetchall_results=[[dataclasses.astuple(collection)]])

    listed = await CatalogRepository(pool).list_public_collections_containing(game_id)

    assert listed == ([collection], total)
    assert pool.executed == [
        (PUBLIC_COLLECTIONS_CONTAINING_SQL, (game_id, DEFAULT_COLLECTIONS_LIMIT)),
        (PUBLIC_COLLECTIONS_CONTAINING_COUNT_SQL, (game_id,)),
    ]


async def test_list_genres_flattens_the_assigned_genres_to_names():
    first, second = new_genre_name(), new_genre_name()
    pool = FakePool(fetchall_results=[[(first,), (second,)]])

    genres = await CatalogRepository(pool).list_genres()

    assert genres == [first, second]
    assert pool.statements == [LIST_ASSIGNED_GENRES_SQL]


async def test_a_game_the_catalog_holds_exists():
    game_id = new_game_id()
    pool = FakePool(fetchone_results=[(game_id,)])

    assert await CatalogRepository(pool).game_exists(game_id) is True
    assert pool.executed == [(GAME_EXISTS_SQL, (game_id,))]


async def test_a_game_the_catalog_lacks_does_not_exist():
    assert await CatalogRepository(FakePool()).game_exists(new_game_id()) is False


async def test_title_id_for_game_reads_the_catalog_row_of_that_game():
    game_id, title_id = new_game_id(), new_ps4_title_id()
    pool = FakePool(fetchone_results=[(title_id,)])

    assert await CatalogRepository(pool).title_id_for_game(game_id) == title_id
    assert pool.executed == [(TITLE_ID_FOR_GAME_SQL, (game_id,))]


async def test_title_id_for_game_returns_none_when_the_catalog_holds_no_psn_identifier():
    assert await CatalogRepository(FakePool()).title_id_for_game(new_game_id()) is None


async def test_size_estimates_map_every_column():
    estimate = SizeEstimate(
        estimate_id=lowercase_token(),
        title_pattern=lowercase_token(),
        aaa_tier=lowercase_token(),
        genre_class=lowercase_token(),
        platform=ConsolePlatform.PS4,
        size_gb=new_install_size_gb(),
    )
    row = (
        estimate.estimate_id,
        estimate.title_pattern,
        estimate.aaa_tier,
        estimate.genre_class,
        estimate.platform,
        estimate.size_gb,
    )
    pool = FakePool(fetchall_results=[[row]])

    assert await CatalogRepository(pool).get_size_estimates() == [estimate]
    assert pool.statements == [SIZE_ESTIMATES_SQL]


async def test_backfill_writes_the_parsed_price_and_stamps_when_it_was_fetched():
    price = StorePrice(
        is_free=False,
        tied_to_subscription=True,
        base_cents=new_price_cents(),
        discounted_cents=new_price_cents(),
        discount_text=lowercase_token(),
    )
    pool = FakePool(fetchone_results=[(new_game_id(),)])

    await CatalogRepository(pool).backfill_store_products([_store_product(price=price)])

    _title_id, _game_id, _product_id, _cover, _raw, *written = _params_of(pool, CACHE_STORE_PRODUCT_SQL)
    assert written == [*dataclasses.astuple(price), True]


async def test_backfill_without_a_price_node_leaves_a_stored_price_alone():
    pool = FakePool(fetchone_results=[(new_game_id(),)])

    await CatalogRepository(pool).backfill_store_products([_store_product()])

    *_columns, price_was_fetched = _params_of(pool, CACHE_STORE_PRODUCT_SQL)
    assert price_was_fetched is False
    assert KEEP_STORED_PRICE_TIME in CACHE_STORE_PRODUCT_SQL


async def test_backfill_keeps_the_whole_product_node_the_walk_already_paid_for():
    node = {lowercase_token(): {lowercase_token(): lowercase_token()}}
    game_id, product = new_game_id(), _store_product(raw=node, cover_image_url=new_cover_image_url())
    pool = FakePool(fetchone_results=[(game_id,)])

    await CatalogRepository(pool).backfill_store_products([product])

    title_id, cached_game_id, product_id, cover, raw, *_price = _params_of(pool, CACHE_STORE_PRODUCT_SQL)
    assert (title_id, cached_game_id, product_id) == (product.np_title_id, game_id, product.product_id)
    assert (cover, raw.obj) == (product.cover_image_url, node)


async def test_backfill_never_blanks_a_stored_payload_with_an_empty_one():
    assert KEEP_STORED_PAYLOAD in CACHE_STORE_PRODUCT_SQL


async def test_backfill_of_a_held_title_locks_it_finds_it_and_opens_its_enrichment_row():
    title, game_id = new_game_title(), new_game_id()
    pool = FakePool(fetchone_results=[(game_id,)])

    await CatalogRepository(pool).backfill_store_products([_store_product(name=title, np_title_id=None)])

    assert pool.executed == [
        (LOCK_TITLE_SQL, (GAME_UPSERT_ADVISORY_LOCK_CLASS, title.lower())),
        (FIND_GAME_BY_TITLE_SQL, (title.lower(),)),
        (OPEN_ENRICHMENT_SQL, (game_id,)),
    ]


async def test_backfill_fills_a_walked_cover_into_a_game_that_has_none():
    game_id, cover = new_game_id(), new_cover_image_url()
    pool = FakePool(fetchone_results=[(game_id,)])

    await CatalogRepository(pool).backfill_store_products([_store_product(cover_image_url=cover)])

    assert _params_of(pool, FILL_STORE_COVER_SQL) == (cover, game_id)


async def test_backfill_keys_a_store_product_the_way_a_library_refresh_would():
    title = new_game_title()
    pool = FakePool(fetchone_results=[None, (new_game_id(),)])

    await CatalogRepository(pool).backfill_store_products([_store_product(name=title + TRADEMARK_SYMBOLS)])

    assert _params_of(pool, FIND_GAME_BY_TITLE_SQL) == (title.lower(),)
    assert _params_of(pool, INSERT_WALKED_GAME_SQL) == (title, title.lower(), ContentKind.GAME, None)


async def test_backfill_counts_the_games_it_created_and_the_covers_it_cached():
    created, held = _store_product(cover_image_url=new_cover_image_url()), _store_product()
    pool = FakePool(fetchone_results=[None, (new_game_id(),), (new_game_id(),)])

    counts = await CatalogRepository(pool).backfill_store_products([created, held])

    assert counts == (len([created]), len([created]))


async def test_backfill_skips_a_product_with_no_name_left_after_normalization():
    pool = FakePool()

    counts = await CatalogRepository(pool).backfill_store_products([_store_product(name=TRADEMARK_SYMBOLS)])

    assert (counts, pool.executed) == ((NO_GAMES, NO_GAMES), [])


async def test_store_id_lookup_reports_only_the_ids_that_resolved():
    resolved_id, unresolved_id, game_id = new_concept_id(), new_store_product_id(), new_game_id()
    pool = FakePool(fetchall_results=[[(resolved_id, game_id), (unresolved_id, None)]])

    resolved = await CatalogRepository(pool).game_ids_for_store_ids([resolved_id, unresolved_id])

    assert resolved == {resolved_id: game_id}
    assert pool.executed == [(RESOLVE_STORE_IDS_SQL, ([resolved_id, unresolved_id],))]


async def test_store_id_lookup_opens_no_connection_for_an_empty_page():
    pool = FakePool()

    assert await CatalogRepository(pool).game_ids_for_store_ids([]) == {}
    assert pool.connections == []


async def test_store_id_lookup_prefers_the_concept_id_over_either_product_id():
    ladder = (ONLY_GAME_OF_CONCEPT_SQL, GAME_LINKED_TO_PRODUCT_SQL, GAME_CACHED_UNDER_PRODUCT_SQL)
    positions = [RESOLVE_STORE_IDS_SQL.index(rung) for rung in ladder]
    assert positions == sorted(positions)


async def test_linking_a_store_concept_writes_the_concept_row_and_fills_only_an_empty_cover():
    game_id, concept_id, cover = new_game_id(), new_concept_id(), new_cover_image_url()
    product_id = new_store_product_id(new_ps5_title_id())
    pool = FakePool()

    await CatalogRepository(pool).link_store_concept(
        game_id, concept_id=concept_id, product_id=product_id, cover_image_url=cover
    )

    assert pool.executed == [
        (LINK_STORE_CONCEPT_SQL, (concept_id, game_id, product_id)),
        (FILL_STORE_COVER_SQL, (cover, game_id)),
    ]


async def test_linking_a_store_concept_without_a_cover_touches_only_game_concepts():
    pool = FakePool()

    await CatalogRepository(pool).link_store_concept(
        new_game_id(), concept_id=new_concept_id(), product_id=None, cover_image_url=None
    )

    assert pool.statements == [LINK_STORE_CONCEPT_SQL]


async def test_admitting_a_store_title_creates_the_game_its_concept_and_an_enrichment_row():
    concept_id, game_id, title = new_concept_id(), new_game_id(), new_game_title()
    product_id = new_store_product_id(new_ps5_title_id())
    pool = FakePool(fetchone_results=[None, None, (game_id,)])

    admitted = await CatalogRepository(pool).admit_store_game(concept_id=concept_id, name=title, product_id=product_id)

    assert admitted == (game_id, True)
    assert pool.executed == [
        (LOCK_TITLE_SQL, (GAME_UPSERT_ADVISORY_LOCK_CLASS, title.lower())),
        (FIND_GAME_BY_CONCEPT_AND_TITLE_SQL, (concept_id, title.lower())),
        (SIBLINGS_UNDER_CONCEPT_SQL, (concept_id,)),
        (FIND_GAME_BY_TITLE_SQL, (title.lower(),)),
        (INSERT_ADMITTED_GAME_SQL, (title, title.lower(), None)),
        (LINK_STORE_CONCEPT_SQL, (concept_id, game_id, product_id)),
        (OPEN_ENRICHMENT_SQL, (game_id,)),
    ]


async def test_admitting_a_store_title_reads_and_inserts_inside_one_transaction():
    pool = FakePool(fetchone_results=[None, None, (new_game_id(),)])

    await CatalogRepository(pool).admit_store_game(concept_id=new_concept_id(), name=new_game_title())

    assert [conn.transactions_opened for conn in pool.connections] == [ONE_TRANSACTION]


def test_a_catalog_request_can_name_every_content_kind_and_all_of_them():
    assert set(CatalogKind) == {*ContentKind, CatalogKind.ALL}


async def test_the_title_lock_uses_the_class_the_functions_worker_locks_under():
    assert GAME_UPSERT_ADVISORY_LOCK_CLASS == FUNCTIONS_WORKER_TITLE_LOCK_CLASS


async def test_admitting_a_store_title_keeps_the_cover_the_search_already_returned():
    title, cover = new_game_title(), new_cover_image_url()
    pool = FakePool(fetchone_results=[None, None, (new_game_id(),)])

    await CatalogRepository(pool).admit_store_game(concept_id=new_concept_id(), name=title, cover_image_url=cover)

    assert _params_of(pool, INSERT_ADMITTED_GAME_SQL) == (title, title.lower(), cover)


async def test_admitting_a_title_the_catalog_holds_by_name_links_it_and_fills_only_an_empty_cover():
    concept_id, game_id, title = new_concept_id(), new_game_id(), new_game_title()
    cover = new_cover_image_url()
    pool = FakePool(fetchone_results=[None, (game_id,)])

    admitted = await CatalogRepository(pool).admit_store_game(concept_id=concept_id, name=title, cover_image_url=cover)

    assert admitted == (game_id, False)
    assert pool.executed == [
        (LOCK_TITLE_SQL, (GAME_UPSERT_ADVISORY_LOCK_CLASS, title.lower())),
        (FIND_GAME_BY_CONCEPT_AND_TITLE_SQL, (concept_id, title.lower())),
        (SIBLINGS_UNDER_CONCEPT_SQL, (concept_id,)),
        (FIND_GAME_BY_TITLE_SQL, (title.lower(),)),
        (FILL_STORE_COVER_SQL, (cover, game_id)),
        (LINK_STORE_CONCEPT_SQL, (concept_id, game_id, None)),
        (OPEN_ENRICHMENT_SQL, (game_id,)),
    ]


async def test_admitting_a_title_whose_concept_is_already_mapped_writes_nothing_new():
    game_id = new_game_id()
    pool = FakePool(fetchone_results=[(game_id,)])

    admitted = await CatalogRepository(pool).admit_store_game(concept_id=new_concept_id(), name=new_game_title())

    assert admitted == (game_id, False)
    assert pool.statements == [LOCK_TITLE_SQL, FIND_GAME_BY_CONCEPT_AND_TITLE_SQL]


async def test_admitting_an_edition_of_a_product_a_shared_concept_holds_reuses_that_products_game():
    base_title, edition_keyword, game_id = new_game_title(), lowercase_token(), new_game_id()
    siblings = [
        (game_id, f"{base_title.lower()} {edition_keyword}"),
        (new_game_id(), f"{base_title.lower()} {lowercase_token()}"),
    ]
    pool = FakePool(fetchall_results=[siblings, [(edition_keyword,)]])

    admitted = await CatalogRepository(pool).admit_store_game(concept_id=new_concept_id(), name=base_title)

    assert admitted == (game_id, False)
    assert pool.statements == [
        LOCK_TITLE_SQL,
        FIND_GAME_BY_CONCEPT_AND_TITLE_SQL,
        SIBLINGS_UNDER_CONCEPT_SQL,
        EDITION_KEYWORDS_SQL,
    ]


async def test_admitting_a_name_two_siblings_share_a_family_with_falls_through_to_the_title_lookup():
    base_title, edition_keyword, game_id = new_game_title(), lowercase_token(), new_game_id()
    edition_title = f"{base_title.lower()} {edition_keyword}"
    siblings = [(new_game_id(), edition_title), (new_game_id(), edition_title)]
    pool = FakePool(
        fetchone_results=[None, None, (game_id,)],
        fetchall_results=[siblings, [(edition_keyword,)]],
    )

    admitted = await CatalogRepository(pool).admit_store_game(concept_id=new_concept_id(), name=base_title)

    assert admitted == (game_id, True)


async def test_admitting_a_name_no_sibling_family_matches_falls_through_to_the_title_lookup():
    game_id = new_game_id()
    siblings = [(new_game_id(), new_game_title().lower())]
    pool = FakePool(
        fetchone_results=[None, None, (game_id,)],
        fetchall_results=[siblings, [(lowercase_token(),)]],
    )

    admitted = await CatalogRepository(pool).admit_store_game(concept_id=new_concept_id(), name=new_game_title())

    assert admitted == (game_id, True)
    assert INSERT_ADMITTED_GAME_SQL in pool.statements


async def test_admitting_a_store_title_keys_it_the_way_a_library_refresh_would():
    title = new_game_title()
    pool = FakePool(fetchone_results=[None, None, (new_game_id(),)])

    await CatalogRepository(pool).admit_store_game(
        concept_id=new_concept_id(), name=new_blank() + title + TRADEMARK_SYMBOLS + new_blank()
    )

    assert _params_of(pool, LOCK_TITLE_SQL) == (GAME_UPSERT_ADVISORY_LOCK_CLASS, title.lower())
    assert _params_of(pool, FIND_GAME_BY_TITLE_SQL) == (title.lower(),)
    assert _params_of(pool, INSERT_ADMITTED_GAME_SQL) == (title, title.lower(), None)


async def test_admitting_a_store_title_with_no_name_left_after_normalization_is_refused():
    repo, concept_id = CatalogRepository(FakePool()), new_concept_id()

    with pytest.raises(ValueError, match=exactly(NAMELESS_STORE_TITLE_MESSAGE)):
        await repo.admit_store_game(concept_id=concept_id, name=TRADEMARK_SYMBOLS)
