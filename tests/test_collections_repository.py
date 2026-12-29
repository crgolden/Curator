from __future__ import annotations

import dataclasses
import json

import pytest

from curator.catalog.cover_art import SQUARE_COVER_ART_SQL
from curator.collections.collection_spec import CAPACITY_FILL_KIND, FILTER_LIST_KIND, CollectionSpec
from curator.collections.filter_predicate import GenreIn, predicate_to_dict
from curator.collections.game_candidate import GameCandidate
from curator.collections.repository import (
    ACTIVE_ONLY_CLAUSE,
    BOUND_SIZE_PLATFORM_SQL,
    BROWSABLE_CANDIDATE_CLAUSE,
    CLAUSE_SEPARATOR,
    CLEAR_DEFINITION_ITEMS_SQL,
    COLLECTION_FOLLOWER_COUNT_SQL,
    COUNT_CANDIDATES_MISSING_TROPHY_DATA_SQL,
    COUNT_DEFINITIONS_SQL,
    DELETE_DEFINITION_SQL,
    EXISTING_GAME_IDS_SQL,
    FIRST_RANK,
    GET_DEFINITION_BY_SHARE_SLUG_SQL,
    GET_DEFINITION_SQL,
    INSERT_EXCLUDED_RUN_ITEM_SQL,
    INSERT_INCLUDED_RUN_ITEM_SQL,
    INSERT_ITEMS_SQL,
    IS_FOLLOWING_COLLECTION_SQL,
    IS_FREE_TO_PLAY_SQL,
    LIST_CANDIDATES_SQL,
    LIST_DEFINITION_ITEMS_SQL,
    LIST_DEFINITIONS_SQL,
    LIST_MEASURED_SIZES_SQL,
    LIST_PLATFORM_MEDIA_CEILINGS_SQL,
    LIST_USER_CONSOLES_SQL,
    MIN_COMPLETION_CLAUSE,
    NOT_INSTALLED_ON_CLAUSE,
    OWNED_SIZE_PLATFORM_SQL,
    PLATFORM_OWNED_CLAUSE,
    PUBLIC_ONLY_CLAUSE,
    RETARGET_INSTALL_CONSOLE_SQL,
    SAVE_DEFINITION_SQL,
    SAVE_RUN_SQL,
    STORAGE_DEVICES_INSTALLED_GAME_IDS_SQL,
    UPDATE_DEFINITION_SQL,
    UPSERT_MEASURED_SIZE_SQL,
    USER_HAS_TROPHY_DATA_SQL,
    VISIBILITY_UNLISTED,
    CollectionDefinition,
    CollectionItem,
    CollectionsRepository,
    MeasuredSize,
    RawCandidateRow,
    UserConsole,
)
from curator.psn.title_platform import CONSOLE_PLATFORM_IDS, ConsolePlatform
from curator.testing.generated import (
    lowercase_token,
    new_console_id,
    new_cover_image_url,
    new_definition_id,
    new_flag,
    new_game_id,
    new_game_title,
    new_genre_name,
    new_identity_sub,
    new_np_communication_id,
    new_percent_completed,
    new_positive_count,
    new_psn_rating,
    new_review_score,
    new_run_id,
    new_share_slug,
    new_size_gb,
    new_small_count,
    new_storage_device_id,
    new_utc_instant,
)

NO_ROWS_AFFECTED = 0
NO_FOLLOWERS = 0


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

    @property
    def executed(self):
        return [statement for conn in self.connections for statement in conn.executed]


def _candidate() -> GameCandidate:
    return GameCandidate(
        game_id=new_game_id(),
        title=new_game_title(),
        genre=new_genre_name(),
        aaa_tier=lowercase_token(),
        franchise=new_game_title(),
        composite_score=new_review_score(),
        rank_score=new_small_count(),
        size_gb=new_size_gb(),
    )


def _candidates_sql(*filters, size_platform=OWNED_SIZE_PLATFORM_SQL, completion=()):
    return LIST_CANDIDATES_SQL.format(
        size_platform=size_platform,
        filter_clauses=CLAUSE_SEPARATOR.join(filters),
        completion_clause=CLAUSE_SEPARATOR.join(completion),
    )


def _full_spec() -> CollectionSpec:
    return CollectionSpec(
        kind=FILTER_LIST_KIND,
        console_id=new_console_id(),
        genre_filter=(new_genre_name(), new_genre_name()),
        min_score=new_review_score(),
        aaa_tier_filter=lowercase_token(),
        sort_order=lowercase_token(),
        include_inactive=new_flag(),
        min_percent_completed=new_percent_completed(),
        filter_predicate=GenreIn(values=(new_genre_name(), new_genre_name())),
        exclude_installed_on=(new_console_id(), new_console_id()),
    )


def _bare_spec() -> CollectionSpec:
    return CollectionSpec(kind=FILTER_LIST_KIND)


def _definition(spec: CollectionSpec) -> CollectionDefinition:
    return CollectionDefinition(
        definition_id=new_definition_id(),
        identity_sub=new_identity_sub(),
        name=new_game_title(),
        kind=spec.kind,
        console_id=spec.console_id,
        genre_filter=spec.genre_filter,
        min_score=spec.min_score,
        aaa_tier_filter=spec.aaa_tier_filter,
        sort_order=spec.sort_order,
        description=new_game_title(),
        include_inactive=spec.include_inactive,
        min_percent_completed=spec.min_percent_completed,
        filter_predicate=spec.filter_predicate,
        visibility=VISIBILITY_UNLISTED,
        share_slug=new_share_slug(),
        item_count=new_positive_count(),
        exclude_installed_on=spec.exclude_installed_on,
        install_target_console_id=new_console_id(),
    )


def _definition_row(definition: CollectionDefinition) -> tuple[object, ...]:
    predicate = definition.filter_predicate
    return (
        definition.definition_id,
        definition.identity_sub,
        definition.name,
        definition.kind,
        definition.console_id,
        list(definition.genre_filter),
        definition.min_score,
        definition.aaa_tier_filter,
        definition.sort_order,
        definition.description,
        definition.include_inactive,
        definition.min_percent_completed,
        None if predicate is None else predicate_to_dict(predicate),
        definition.visibility,
        definition.share_slug,
        definition.item_count,
        list(definition.exclude_installed_on),
        definition.install_target_console_id,
    )


def _item(*, owner_has_access: bool) -> CollectionItem:
    return CollectionItem(
        game_id=new_game_id(),
        rank=new_positive_count(),
        title=new_game_title(),
        franchise=lowercase_token(),
        genre=new_genre_name(),
        aaa_tier=lowercase_token(),
        critical_score=new_review_score(),
        oc_score=new_review_score(),
        psn_rating=new_psn_rating(),
        cover_image_url=new_cover_image_url(),
        owner_has_access=owner_has_access,
        installed_on_target=new_flag(),
    )


def _ranked_inserts(definition_id, game_ids):
    return [
        (INSERT_ITEMS_SQL, (definition_id, game_id, rank)) for rank, game_id in enumerate(game_ids, start=FIRST_RANK)
    ]


async def test_installed_game_ids_are_grouped_under_each_named_device_and_a_device_with_none_is_kept():
    first_device_id, second_device_id, bare_device_id = (
        new_storage_device_id(),
        new_storage_device_id(),
        new_storage_device_id(),
    )
    device_ids = [first_device_id, second_device_id, bare_device_id]
    first_game_id, second_game_id, third_game_id = new_game_id(), new_game_id(), new_game_id()
    pool = FakePool(
        fetchall_results=[
            [
                (first_device_id, first_game_id),
                (first_device_id, second_game_id),
                (second_device_id, third_game_id),
            ]
        ]
    )

    installed = await CollectionsRepository(pool).list_installed_game_ids_by_storage_device(device_ids)

    assert installed == {
        first_device_id: {first_game_id, second_game_id},
        second_device_id: {third_game_id},
        bare_device_id: set(),
    }
    assert pool.executed == [(STORAGE_DEVICES_INSTALLED_GAME_IDS_SQL, (device_ids,))]


async def test_installed_game_ids_ask_nothing_when_no_device_is_named():
    pool = FakePool()

    installed = await CollectionsRepository(pool).list_installed_game_ids_by_storage_device([])

    assert installed == {}
    assert pool.connections == []


async def test_a_stored_console_is_read_back_whole_and_its_buffer_reduces_its_capacity():
    identity_sub = new_identity_sub()
    console = UserConsole(
        console_id=new_console_id(),
        name=new_game_title(),
        platform=ConsolePlatform.PS5,
        raw_capacity_gb=new_size_gb(),
        update_buffer_gb=new_size_gb(),
        routing_genres=(new_genre_name(), new_genre_name()),
        fill_order=new_small_count(),
        model=lowercase_token(),
    )
    pool = FakePool(fetchall_results=[[dataclasses.astuple(console)]])

    consoles = await CollectionsRepository(pool).list_user_consoles(identity_sub)

    assert consoles == [console]
    assert [stored.effective_capacity_gb for stored in consoles] == [console.raw_capacity_gb - console.update_buffer_gb]
    assert pool.executed == [(LIST_USER_CONSOLES_SQL, (identity_sub,))]


async def test_a_candidate_row_is_read_back_whole():
    candidate = RawCandidateRow(
        game_id=new_game_id(),
        title=new_game_title(),
        genre=new_genre_name(),
        aaa_tier=lowercase_token(),
        franchise=lowercase_token(),
        critical_score=new_review_score(),
        oc_score=new_review_score(),
        psn_rating=new_psn_rating(),
        is_free_to_play=new_flag(),
        measured_size_gb=new_size_gb(),
        np_communication_id=new_np_communication_id(),
        percent_completed=new_percent_completed(),
        download_size_bytes=new_positive_count(),
    )
    pool = FakePool(fetchall_results=[[dataclasses.astuple(candidate)]])

    assert await CollectionsRepository(pool).list_candidates(new_identity_sub()) == [candidate]


async def test_candidates_are_the_active_browsable_games_sized_for_the_platforms_owned_by_default():
    identity_sub = new_identity_sub()
    pool = FakePool()

    await CollectionsRepository(pool).list_candidates(identity_sub)

    assert pool.executed == [(_candidates_sql(ACTIVE_ONLY_CLAUSE, BROWSABLE_CANDIDATE_CLAUSE), (identity_sub,))]


async def test_the_completion_floor_binds_after_the_candidate_filters():
    identity_sub, completion_floor = new_identity_sub(), new_percent_completed()
    pool = FakePool()

    await CollectionsRepository(pool).list_candidates(identity_sub, min_percent_completed=completion_floor)

    expected = _candidates_sql(ACTIVE_ONLY_CLAUSE, BROWSABLE_CANDIDATE_CLAUSE, completion=(MIN_COMPLETION_CLAUSE,))
    assert pool.executed == [(expected, (identity_sub, completion_floor))]


@pytest.mark.parametrize("platform", CONSOLE_PLATFORM_IDS)
async def test_a_platform_run_binds_the_platform_to_both_size_lookups_and_the_ownership_filter(platform):
    identity_sub = new_identity_sub()
    pool = FakePool()

    await CollectionsRepository(pool).list_candidates(identity_sub, platform=platform)

    expected = _candidates_sql(
        PLATFORM_OWNED_CLAUSE,
        ACTIVE_ONLY_CLAUSE,
        BROWSABLE_CANDIDATE_CLAUSE,
        size_platform=BOUND_SIZE_PLATFORM_SQL,
    )
    assert pool.executed == [(expected, (platform, platform, identity_sub, platform))]


async def test_candidates_read_free_to_play_from_the_walked_store_price():
    pool = FakePool()

    await CollectionsRepository(pool).list_candidates(new_identity_sub())

    ((sql, _params),) = pool.executed
    assert IS_FREE_TO_PLAY_SQL in sql


async def test_a_capacity_fill_keeps_the_games_that_are_not_browsable():
    identity_sub = new_identity_sub()
    pool = FakePool()

    await CollectionsRepository(pool).list_candidates(identity_sub, include_non_games=True)

    assert pool.executed == [(_candidates_sql(ACTIVE_ONLY_CLAUSE), (identity_sub,))]


async def test_including_inactive_entitlements_drops_only_the_active_clause():
    identity_sub = new_identity_sub()
    pool = FakePool()

    await CollectionsRepository(pool).list_candidates(identity_sub, include_inactive=True)

    assert pool.executed == [(_candidates_sql(BROWSABLE_CANDIDATE_CLAUSE), (identity_sub,))]


async def test_excluding_games_installed_elsewhere_binds_the_owner_and_the_named_consoles():
    identity_sub = new_identity_sub()
    console_ids = (new_console_id(), new_console_id())
    pool = FakePool()

    await CollectionsRepository(pool).list_candidates(identity_sub, exclude_installed_on=console_ids)

    expected = _candidates_sql(ACTIVE_ONLY_CLAUSE, NOT_INSTALLED_ON_CLAUSE, BROWSABLE_CANDIDATE_CLAUSE)
    assert pool.executed == [(expected, (identity_sub, identity_sub, list(console_ids)))]


async def test_counting_candidates_without_trophy_data_applies_the_same_filters_and_no_floor():
    identity_sub, excluded_console_id = new_identity_sub(), new_console_id()
    missing_count = new_positive_count()
    pool = FakePool(fetchone_results=[(missing_count,)])

    counted = await CollectionsRepository(pool).count_candidates_missing_trophy_data(
        identity_sub, platform=ConsolePlatform.PS5, exclude_installed_on=(excluded_console_id,)
    )

    clauses = CLAUSE_SEPARATOR.join(
        (PLATFORM_OWNED_CLAUSE, ACTIVE_ONLY_CLAUSE, NOT_INSTALLED_ON_CLAUSE, BROWSABLE_CANDIDATE_CLAUSE)
    )
    assert counted == missing_count
    assert pool.executed == [
        (
            COUNT_CANDIDATES_MISSING_TROPHY_DATA_SQL.format(clauses=clauses),
            (identity_sub, ConsolePlatform.PS5, identity_sub, [excluded_console_id]),
        )
    ]


@pytest.mark.parametrize("stored", [True, False])
async def test_a_user_has_trophy_data_exactly_when_the_store_says_so(stored):
    identity_sub = new_identity_sub()
    pool = FakePool(fetchone_results=[(stored,)])

    assert await CollectionsRepository(pool).user_has_trophy_data(identity_sub) is stored
    assert pool.executed == [(USER_HAS_TROPHY_DATA_SQL, (identity_sub,))]


async def test_platform_media_ceilings_are_keyed_by_platform():
    ceilings = {ConsolePlatform.PSP: new_size_gb(), ConsolePlatform.PSVITA: new_size_gb()}
    pool = FakePool(fetchall_results=[list(ceilings.items())])

    assert await CollectionsRepository(pool).list_platform_media_ceilings() == ceilings
    assert pool.executed == [(LIST_PLATFORM_MEDIA_CEILINGS_SQL, None)]


async def test_saving_a_definition_binds_every_field_of_its_spec_beside_a_share_slug():
    identity_sub, name, description = new_identity_sub(), new_game_title(), new_game_title()
    stored_definition_id, install_target_console_id = new_definition_id(), new_console_id()
    predicate = GenreIn(values=(new_genre_name(), new_genre_name()))
    spec = dataclasses.replace(_full_spec(), filter_predicate=predicate)
    pool = FakePool(fetchone_results=[(stored_definition_id,)])

    definition_id = await CollectionsRepository(pool).save_definition(
        identity_sub,
        name,
        spec,
        description=description,
        install_target_console_id=install_target_console_id,
    )

    ((sql, (*described, share_slug, excluded_consoles, install_target)),) = pool.executed
    assert definition_id == stored_definition_id
    assert sql == SAVE_DEFINITION_SQL
    assert described == [
        identity_sub,
        name,
        description,
        spec.kind,
        spec.console_id,
        list(spec.genre_filter),
        spec.min_score,
        spec.aaa_tier_filter,
        spec.sort_order,
        spec.include_inactive,
        spec.min_percent_completed,
        json.dumps(predicate_to_dict(predicate)),
    ]
    assert share_slug
    assert excluded_consoles == list(spec.exclude_installed_on)
    assert install_target == install_target_console_id


async def test_saving_a_bare_definition_leaves_every_unset_field_null():
    identity_sub, name = new_identity_sub(), new_game_title()
    pool = FakePool(fetchone_results=[(new_definition_id(),)])

    await CollectionsRepository(pool).save_definition(identity_sub, name, _bare_spec())

    ((_sql, (*described, _share_slug, excluded_consoles, install_target)),) = pool.executed
    assert described == [identity_sub, name, None, FILTER_LIST_KIND, None, [], None, None, None, False, None, None]
    assert excluded_consoles == []
    assert install_target is None


async def test_every_saved_definition_gets_a_share_slug_of_its_own():
    pool = FakePool(fetchone_results=[(new_definition_id(),)])
    repository = CollectionsRepository(pool)

    await repository.save_definition(new_identity_sub(), new_game_title(), _bare_spec())
    await repository.save_definition(new_identity_sub(), new_game_title(), _bare_spec())

    first_slug, second_slug = [share_slug for _sql, (*_described, share_slug, _excluded, _target) in pool.executed]
    assert first_slug != second_slug


async def test_saving_a_definition_ranks_its_games_by_position_and_keeps_the_first_of_a_duplicate():
    definition_id = new_definition_id()
    first_game_id, second_game_id = new_game_id(), new_game_id()
    pool = FakePool(fetchone_results=[(definition_id,)])

    await CollectionsRepository(pool).save_definition(
        new_identity_sub(),
        new_game_title(),
        _bare_spec(),
        game_ids=(second_game_id, first_game_id, second_game_id),
    )

    _saved, *item_inserts = pool.executed
    assert item_inserts == _ranked_inserts(definition_id, (second_game_id, first_game_id))


@pytest.mark.parametrize("spec_of", [_full_spec, _bare_spec])
async def test_a_stored_definition_is_read_back_whole_and_rebuilds_its_spec(spec_of):
    spec = spec_of()
    definition = _definition(spec)
    pool = FakePool(fetchall_results=[[_definition_row(definition)]])

    definitions = await CollectionsRepository(pool).list_definitions(definition.identity_sub)

    assert definitions == [definition]
    assert [stored.to_spec() for stored in definitions] == [spec]
    assert pool.executed == [(LIST_DEFINITIONS_SQL, (definition.identity_sub,))]


async def test_reading_one_definition_is_scoped_to_its_owner():
    definition = _definition(_bare_spec())
    pool = FakePool(fetchone_results=[_definition_row(definition)])

    stored = await CollectionsRepository(pool).get_definition(definition.identity_sub, definition.definition_id)

    assert stored == definition
    assert pool.executed == [(GET_DEFINITION_SQL, (definition.identity_sub, definition.definition_id))]


async def test_reading_a_definition_that_is_not_there_returns_none():
    assert await CollectionsRepository(FakePool()).get_definition(new_identity_sub(), new_definition_id()) is None


@pytest.mark.parametrize(
    ("public_only", "expected_sql"),
    [(False, COUNT_DEFINITIONS_SQL), (True, COUNT_DEFINITIONS_SQL + PUBLIC_ONLY_CLAUSE)],
)
async def test_only_a_count_for_someone_else_is_narrowed_to_public_definitions(public_only, expected_sql):
    owner_sub, stored_count = new_identity_sub(), new_positive_count()
    pool = FakePool(fetchone_results=[(stored_count,)])

    count = await CollectionsRepository(pool).count_definitions(owner_sub, public_only=public_only)

    assert count == stored_count
    assert pool.executed == [(expected_sql, (owner_sub,))]


async def test_a_share_slug_reads_its_definition_whoever_owns_it():
    share_slug = new_share_slug()
    pool = FakePool()

    assert await CollectionsRepository(pool).get_definition_by_share_slug(share_slug) is None
    assert pool.executed == [(GET_DEFINITION_BY_SHARE_SLUG_SQL, (share_slug,))]


async def test_existing_game_ids_returns_only_the_ids_the_catalog_holds():
    known_game_id, unknown_game_id = new_game_id(), new_game_id()
    pool = FakePool(fetchall_results=[[(known_game_id,)]])

    known = await CollectionsRepository(pool).existing_game_ids((known_game_id, unknown_game_id))

    assert known == {known_game_id}
    assert pool.executed == [(EXISTING_GAME_IDS_SQL, ([known_game_id, unknown_game_id],))]


async def test_existing_game_ids_asks_nothing_when_none_are_named():
    pool = FakePool()

    assert await CollectionsRepository(pool).existing_game_ids(()) == set()
    assert pool.connections == []


@pytest.mark.parametrize("owner_has_access", [True, False])
async def test_a_stored_item_is_read_back_whole_with_the_owners_access(owner_has_access):
    definition_id = new_definition_id()
    item = _item(owner_has_access=owner_has_access)
    pool = FakePool(fetchall_results=[[dataclasses.astuple(item)]])

    items = await CollectionsRepository(pool).list_definition_items(definition_id)

    assert items == [item]
    assert pool.executed == [(LIST_DEFINITION_ITEMS_SQL, (definition_id,))]


def test_the_item_projection_uses_the_shared_cover_art_expression():
    assert SQUARE_COVER_ART_SQL in LIST_DEFINITION_ITEMS_SQL


async def test_renaming_a_definition_leaves_its_membership_and_install_target_alone():
    definition_id, name = new_definition_id(), new_game_title()
    pool = FakePool()

    await CollectionsRepository(pool).update_definition(definition_id, name=name, description=None)

    assert pool.executed == [(UPDATE_DEFINITION_SQL, (name, None, definition_id))]


async def test_replacing_membership_clears_and_refills_it_in_the_same_transaction():
    definition_id, name, description = new_definition_id(), new_game_title(), new_game_title()
    game_ids = (new_game_id(), new_game_id())
    pool = FakePool()

    await CollectionsRepository(pool).update_definition(
        definition_id, name=name, description=description, game_ids=game_ids
    )

    (connection,) = pool.connections
    assert connection.executed == [
        (UPDATE_DEFINITION_SQL, (name, description, definition_id)),
        (CLEAR_DEFINITION_ITEMS_SQL, (definition_id,)),
        *_ranked_inserts(definition_id, game_ids),
    ]


@pytest.mark.parametrize("install_target_of", [new_console_id, lambda: None])
async def test_retargeting_writes_the_console_given_or_clears_it(install_target_of):
    definition_id, name, install_target = new_definition_id(), new_game_title(), install_target_of()
    pool = FakePool()

    await CollectionsRepository(pool).update_definition(
        definition_id,
        name=name,
        description=None,
        install_target_console_id=install_target,
        retarget_install_console=True,
    )

    assert pool.executed == [
        (UPDATE_DEFINITION_SQL, (name, None, definition_id)),
        (RETARGET_INSTALL_CONSOLE_SQL, (install_target, definition_id)),
    ]


async def test_deleting_a_definition_is_scoped_to_its_owner_and_reports_the_row_went():
    identity_sub, definition_id = new_identity_sub(), new_definition_id()
    pool = FakePool(rowcount=new_positive_count())

    assert await CollectionsRepository(pool).delete_definition(identity_sub, definition_id) is True
    assert pool.executed == [(DELETE_DEFINITION_SQL, (identity_sub, definition_id))]


async def test_deleting_a_definition_that_is_not_the_callers_reports_false():
    assert await CollectionsRepository(FakePool()).delete_definition(new_identity_sub(), new_definition_id()) is False


async def test_a_run_is_saved_with_its_included_games_ranked_and_its_excluded_games_unranked():
    identity_sub, stored_run_id = new_identity_sub(), new_run_id()
    snapshot = {lowercase_token(): CAPACITY_FILL_KIND}
    included, excluded = _candidate(), _candidate()
    pool = FakePool(fetchone_results=[(stored_run_id,)])

    run_id = await CollectionsRepository(pool).save_run(identity_sub, None, snapshot, [included], [excluded])

    assert run_id == stored_run_id
    assert pool.executed == [
        (SAVE_RUN_SQL, (identity_sub, None, json.dumps(snapshot))),
        (
            INSERT_INCLUDED_RUN_ITEM_SQL,
            (
                stored_run_id,
                included.game_id,
                FIRST_RANK,
                included.composite_score,
                included.rank_score,
                included.size_gb,
            ),
        ),
        (
            INSERT_EXCLUDED_RUN_ITEM_SQL,
            (stored_run_id, excluded.game_id, excluded.composite_score, excluded.rank_score, excluded.size_gb),
        ),
    ]


@pytest.mark.parametrize("contributor_of", [new_identity_sub, lambda: None])
async def test_a_measured_size_is_read_back_whole_with_or_without_its_contributor(contributor_of):
    measured = MeasuredSize(
        game_id=new_game_id(),
        platform=ConsolePlatform.PS5,
        size_gb=new_size_gb(),
        recorded_by=contributor_of(),
        recorded_at=new_utc_instant(),
    )
    pool = FakePool(fetchall_results=[[dataclasses.astuple(measured)]])

    assert await CollectionsRepository(pool).list_measured_sizes(measured.game_id) == [measured]
    assert pool.executed == [(LIST_MEASURED_SIZES_SQL, (measured.game_id,))]


async def test_recording_a_measured_size_returns_it_with_the_stored_time():
    game_id, size_gb, recorded_by = new_game_id(), new_size_gb(), new_identity_sub()
    recorded_at = new_utc_instant()
    pool = FakePool(fetchone_results=[(recorded_at,)])

    measured = await CollectionsRepository(pool).upsert_measured_size(
        game_id, ConsolePlatform.PS5, size_gb, recorded_by
    )

    assert measured == MeasuredSize(
        game_id=game_id, platform=ConsolePlatform.PS5, size_gb=size_gb, recorded_by=recorded_by, recorded_at=recorded_at
    )
    assert pool.executed == [(UPSERT_MEASURED_SIZE_SQL, (game_id, ConsolePlatform.PS5, size_gb, recorded_by))]


async def test_a_follow_row_means_the_caller_follows_the_collection():
    follower_sub, definition_id = new_identity_sub(), new_definition_id()
    pool = FakePool(fetchone_results=[(new_positive_count(),)])

    assert await CollectionsRepository(pool).is_following_collection(follower_sub, definition_id) is True
    assert pool.executed == [(IS_FOLLOWING_COLLECTION_SQL, (follower_sub, definition_id))]


async def test_no_follow_row_means_the_caller_does_not_follow_the_collection():
    repository = CollectionsRepository(FakePool())

    assert await repository.is_following_collection(new_identity_sub(), new_definition_id()) is False


@pytest.mark.parametrize("follower_count_of", [new_positive_count, lambda: NO_FOLLOWERS])
async def test_the_follower_count_is_the_stored_count_for_that_collection(follower_count_of):
    definition_id, follower_count = new_definition_id(), follower_count_of()
    pool = FakePool(fetchone_results=[(follower_count,)])

    assert await CollectionsRepository(pool).collection_follower_count(definition_id) == follower_count
    assert pool.executed == [(COLLECTION_FOLLOWER_COUNT_SQL, (definition_id,))]
