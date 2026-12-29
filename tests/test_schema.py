from __future__ import annotations

import importlib.util
import json
import os
import re
import uuid
from pathlib import PurePosixPath
from urllib.parse import urlsplit

import psycopg
import pytest
from psycopg import errors as psycopg_errors

from curator.audit.repository import (
    ACTION_ACCOUNT_DELETED,
    ACTION_CHAT_GROUP_RENAMED,
    ACTION_ENRICHMENT_KEY_REJECTED,
    ACTION_FOLLOWED,
    ACTION_FRIEND_REQUEST_SENT,
    ACTION_UNFOLLOWED,
    LOG_ACTION_SQL,
)
from curator.catalog.content_kind import CONTENT_KINDS, ContentKind
from curator.catalog.ps_plus_repository import (
    CATEGORY_WALK_STATE_SQL,
    LAPSED_SQL,
    LEAVING_SQL,
    PS_PLUS_REWARD_MEMBERSHIP_TYPE,
    UNCLAIMED_SQL,
    PsPlusTier,
)
from curator.catalog.repository import (
    LINK_STORE_CONCEPT_SQL,
    PUBLIC_COLLECTIONS_CONTAINING_COUNT_SQL,
    PUBLIC_COLLECTIONS_CONTAINING_SQL,
    RESOLVE_STORE_IDS_SQL,
)
from curator.catalog.stopped_reason import WalkStoppedReason
from curator.collections.collection_spec import FILTER_LIST_KIND
from curator.collections.filter_predicate import And, GenreIn, Or, TierIn, predicate_to_dict
from curator.collections.repository import (
    LIST_DEFINITION_ITEMS_SQL,
    STORAGE_DEVICES_INSTALLED_GAME_IDS_SQL,
    UPSERT_MEASURED_SIZE_SQL,
    VISIBILITIES,
    VISIBILITY_PUBLIC,
    VISIBILITY_UNLISTED,
    CollectionsRepository,
    StorageDeviceKind,
    _item,
)
from curator.jobs.repository import (
    JOB_KIND_ENRICHMENT,
    JOB_KIND_LIBRARY_REFRESH,
    JOB_STATUS_CANCELLED,
    JOB_STATUS_FAILED,
)
from curator.library.repository import LIBRARY_SOURCE_PSN, LibraryRepository
from curator.page_sql import SEARCH_PATTERN
from curator.persistence.repository import DELETE_USER_SQL, Repository
from curator.psn.title_platform import CONSOLE_PLATFORM_IDS, ConsolePlatform
from curator.testing.disposable_database import (
    NO_TEST_DATABASE_MESSAGE,
    NOT_DISPOSABLE_MESSAGE,
    ONCE_PER_RUN,
    SCHEMA_TEST_GROUP,
    TEST_DATABASE_URL_VARIABLE,
    is_disposable_database,
)
from curator.testing.generated import (
    lowercase_token,
    new_account_id,
    new_concept_id,
    new_console_id,
    new_definition_id,
    new_game_id,
    new_game_title,
    new_genre_name,
    new_identity_sub,
    new_non_game_kind,
    new_np_communication_id,
    new_opaque_token,
    new_percent_below,
    new_percent_completed,
    new_positive_count,
    new_ps4_title_id,
    new_rawg_game_id,
    new_share_slug,
    new_short_interval,
    new_size_gb,
    new_small_count,
    new_store_product_id,
    new_utc_instant,
    token_from_first_half_of_alphabet,
    token_from_second_half_of_alphabet,
)
from curator.testing.repository_files import REMATCH_APOSTROPHES_MIGRATION, RUN_MIGRATIONS_SCRIPT
from curator.testing.schema_sql import (
    ACTIVE_PLATFORMS_SQL,
    AVOID_SEQUENTIAL_SCANS_SQL,
    CATALOG_COLUMNS_NAMED_SQL,
    CATALOG_PAYLOAD_SQL,
    CATEGORY_PREFIXES_SQL,
    CHECK_CONSTRAINTS_SQL,
    COLUMNS_NAMED_LIKE_SQL,
    CONCEPT_GAME_SQL,
    COUNT_ACTIONS_SQL,
    COUNT_COLLECTION_FOLLOWS_SQL,
    COUNT_CONCEPT_GAMES_SQL,
    COUNT_CONSOLE_INSTALLS_SQL,
    COUNT_DEFINITION_ITEMS_SQL,
    COUNT_DEVICE_INSTALLS_SQL,
    COUNT_FOLLOWS_SQL,
    COUNT_FRANCHISE_RULES_SQL,
    COUNT_GAME_SQL,
    COUNT_GAMES_SQL,
    COUNT_GAMES_TITLED_LIKE_SQL,
    COUNT_GENRES_SQL,
    COUNT_NAME_OVERRIDES_SQL,
    COUNT_OWNED_ROWS_SQL,
    COUNT_PROFILES_SQL,
    COUNT_PUBLISHER_TIERS_SQL,
    COUNT_RUN_ITEMS_SQL,
    COUNT_SNAPSHOTS_SQL,
    DEAD_COLUMNS_SQL,
    DELETE_CONSOLE_SQL,
    DEVICE_CONSOLE_SQL,
    DEVICE_INSTALL_SQL,
    EDITION_RANKS_SQL,
    ENTRY_ACTIVITY_SQL,
    ENTRY_PLATFORMS_SQL,
    ENTRY_SOURCE_SQL,
    EXPLAIN_TITLE_SEARCH_SQL,
    EXTRA_CATEGORY_SQL,
    FILTER_PREDICATE_SQL,
    FRANCHISE_OF_PATTERN_SQL,
    INDEX_DEFINITION_SQL,
    INSERT_ACTION_SQL,
    INSERT_ATTEMPTED_ENRICHMENT_SQL,
    INSERT_BARE_CATALOG_ROW_SQL,
    INSERT_CANDIDATE_ENTRY_SQL,
    INSERT_CODED_JOB_RUN_SQL,
    INSERT_COLLECTION_FOLLOW_SQL,
    INSERT_COLLECTION_RUN_SQL,
    INSERT_CONCEPT_LINK_SQL,
    INSERT_CONSOLE_INSTALL_SQL,
    INSERT_CONSOLE_SQL,
    INSERT_DEFINITION_ITEM_SQL,
    INSERT_DEFINITION_SQL,
    INSERT_DEVICE_INSTALL_SQL,
    INSERT_DOWNLOAD_SIZE_SQL,
    INSERT_ENRICHMENT_KEY_SQL,
    INSERT_ENTRY_PLATFORM_SQL,
    INSERT_ENTRY_SQL,
    INSERT_EXCLUSION_SQL,
    INSERT_FILTERED_DEFINITION_SQL,
    INSERT_FOLLOW_SQL,
    INSERT_GAME_OF_KIND_SQL,
    INSERT_GAME_SQL,
    INSERT_GENRE_LINK_SQL,
    INSERT_INACTIVE_ENTRY_SQL,
    INSERT_INACTIVE_SNAPSHOT_SQL,
    INSERT_INSTALLED_GAME_SQL,
    INSERT_JOB_RUN_SQL,
    INSERT_KIND_GAME_SQL,
    INSERT_MEASURED_SIZE_SQL,
    INSERT_MEMBERSHIP_SQL,
    INSERT_NAME_OVERRIDE_WITHOUT_PRODUCT_SQL,
    INSERT_PRODUCT_NAME_OVERRIDE_SQL,
    INSERT_PROFILE_SQL,
    INSERT_PULL_SQL,
    INSERT_RAWG_MISS_SQL,
    INSERT_RAWG_ROW_SQL,
    INSERT_RUN_ITEM_SQL,
    INSERT_SHARED_DEFINITION_SQL,
    INSERT_SLUGGED_DEFINITION_SQL,
    INSERT_SNAPSHOT_SQL,
    INSERT_SOURCED_ENTRY_SQL,
    INSERT_STORAGE_DEVICE_SQL,
    INSERT_TARGETED_DEFINITION_SQL,
    INSERT_TARGETED_DEFINITION_WITHOUT_ID_SQL,
    INSERT_TITLED_ENTRY_SQL,
    INSERT_TWO_INSTALLED_DEVICE_GAMES_SQL,
    INSERT_TWO_SNAPSHOTS_SQL,
    INSERT_TWO_STORAGE_DEVICES_SQL,
    INSERT_TWO_TITLED_SNAPSHOTS_SQL,
    INSERT_TWO_USERS_SQL,
    INSERT_UNINSTALLED_DEVICE_GAME_SQL,
    INSERT_UNNUMBERED_CONSOLE_SQL,
    INSERT_UNSHARED_DEFINITION_SQL,
    INSERT_UNTARGETED_DEFINITION_SQL,
    INSERT_USER_JOB_RUN_SQL,
    INSERT_USER_SQL,
    INSERT_VISIBLE_DEFINITION_SQL,
    INSERT_WALK_SQL,
    INSERT_WALKED_TITLE_SQL,
    INSTALL_TARGET_SQL,
    JOB_RUN_ERROR_CODE_SQL,
    JOB_RUN_STATUS_SQL,
    KEY_REJECTIONS_SQL,
    LEGACY_PLATFORM_COLUMNS_SQL,
    MATCHED_ENTRY_SQL,
    MEASURED_BY_SQL,
    MEASURED_SIZE_SQL,
    MEASURED_SIZE_TOTALS_SQL,
    MEDIA_CEILINGS_SQL,
    NORMALIZED_TITLE_SQL,
    PUBLIC_TABLES_SQL,
    RAWG_FETCHED_AT_SQL,
    RAWG_ROW_AGE_SQL,
    RAWG_ROW_SQL,
    RAWG_ROWS_UNDER_THREE_KEYS_SQL,
    RAWG_ROWS_UNDER_TWO_KEYS_SQL,
    REJECT_RAWG_KEY_SQL,
    REWARD_MEMBERSHIP_TYPES_SQL,
    SET_TROPHY_MATCH_SQL,
    TABLES_NAMED_SQL,
    TWO_COLUMNS_SQL,
    UNATTEMPTED_ENRICHMENTS_SQL,
    UNMATCHED_ENTRY_SQL,
)
from curator.testing.schema_tables import (
    ASCII_APOSTROPHE,
    CLOSED_SET_DEFINITION,
    CLOSED_SET_MEMBER,
    EXPECTED_TABLES,
    FUZZY_MATCH,
    GIN_INDEX_METHOD,
    LIVE_PULL_SOURCE,
    MANUAL_SOURCE,
    NEVER_POPULATED_COLUMNS,
    PERSONAL_DATA_COLUMN_PATTERNS,
    PRICE_AND_CONCEPT_COLUMNS,
    PS_PLUS_REWARD_PAYLOAD,
    PSN_CREDENTIAL_REJECTED,
    RAWG_SLUG_KEY,
    RETIRED_RULE_TABLES,
    RETIRED_SEARCH_CACHE_TABLES,
    RUN_ABANDONED,
    SECOND_TYPOGRAPHIC_APOSTROPHE,
    SEEDED_BASE_EDITION_RANK,
    SEEDED_FRANCHISE,
    SEEDED_FRANCHISE_PATTERN,
    SEEDED_MEDIA_CEILINGS_GB,
    SEEDED_REPORTING_NAME_PREFIXES,
    STOPPED_REASON_COLUMN,
    TIER_COLUMN,
    TITLE_SEARCH_INDEX,
    TRIGRAM_OPERATOR_CLASS,
    TYPOGRAPHIC_APOSTROPHE,
    USER_OWNED_TABLES,
)

DATABASE_URL = os.environ.get(TEST_DATABASE_URL_VARIABLE)

if not DATABASE_URL:
    raise RuntimeError(NO_TEST_DATABASE_MESSAGE)

NOTHING = 0
ONE_ROW = 1

pytestmark = [pytest.mark.xdist_group(SCHEMA_TEST_GROUP)]


def _load_run_migrations_module():
    spec = importlib.util.spec_from_file_location(RUN_MIGRATIONS_SCRIPT.stem, RUN_MIGRATIONS_SCRIPT)
    assert spec is not None
    assert spec.loader is not None
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


RUN_MIGRATIONS = _load_run_migrations_module()


def _run_migrations(database_url: str) -> None:
    RUN_MIGRATIONS.run_migrations(database_url)


@pytest.fixture(scope=ONCE_PER_RUN)
def migrated_connection():
    database = PurePosixPath(urlsplit(DATABASE_URL).path).name
    if not is_disposable_database(database):
        raise RuntimeError(NOT_DISPOSABLE_MESSAGE.format(database=database))

    _run_migrations(DATABASE_URL)
    connection = psycopg.connect(DATABASE_URL, autocommit=False)
    try:
        yield connection
    finally:
        connection.rollback()
        connection.close()


@pytest.fixture
def db_connection(migrated_connection):
    with migrated_connection.transaction(force_rollback=True):
        yield migrated_connection


@pytest.fixture
def seeded_user_and_game(db_connection):
    user_sub = str(uuid.uuid4())
    game_id = str(uuid.uuid4())
    title = new_game_title()
    with db_connection.cursor() as cur:
        cur.execute(INSERT_USER_SQL, (user_sub,))
        cur.execute(
            INSERT_GAME_SQL,
            (game_id, title, title.lower()),
        )
    return user_sub, game_id


def test_two_games_cannot_share_a_normalized_title(db_connection, seeded_user_and_game):
    _user_sub, game_id = seeded_user_and_game
    with db_connection.cursor() as cur:
        cur.execute(NORMALIZED_TITLE_SQL, (game_id,))
        (taken_key,) = cur.fetchone()
    differently_cased_title = taken_key.upper()
    with pytest.raises(psycopg_errors.UniqueViolation), db_connection.cursor() as cur:
        cur.execute(
            INSERT_GAME_SQL,
            (str(uuid.uuid4()), differently_cased_title, taken_key),
        )


def test_migration_creates_all_expected_tables(db_connection):
    with db_connection.cursor() as cur:
        cur.execute(PUBLIC_TABLES_SQL)
        actual_tables = {row[0] for row in cur.fetchall()}
    assert actual_tables >= EXPECTED_TABLES


def test_the_catalog_title_search_has_a_trigram_index_to_serve_its_leading_wildcard(db_connection):
    with db_connection.cursor() as cur:
        cur.execute(INDEX_DEFINITION_SQL, (TITLE_SEARCH_INDEX,))
        (definition,) = cur.fetchone()
    assert GIN_INDEX_METHOD in definition
    assert TRIGRAM_OPERATOR_CLASS in definition


def test_the_planner_can_serve_the_catalog_title_search_from_the_trigram_index(db_connection):
    with db_connection.cursor() as cur:
        cur.execute(AVOID_SEQUENTIAL_SCANS_SQL)
        cur.execute(EXPLAIN_TITLE_SEARCH_SQL, (SEARCH_PATTERN.format(lowercase_token()),))
        plan = str(cur.fetchall())
    assert TITLE_SEARCH_INDEX in plan


def test_the_two_psn_search_cache_tables_no_longer_exist(db_connection):
    with db_connection.cursor() as cur:
        cur.execute(TABLES_NAMED_SQL, (list(RETIRED_SEARCH_CACHE_TABLES),))
        surviving = cur.fetchall()
    assert surviving == []


def test_the_two_never_populated_catalog_columns_no_longer_exist(db_connection):
    with db_connection.cursor() as cur:
        cur.execute(
            TWO_COLUMNS_SQL,
            NEVER_POPULATED_COLUMNS,
        )
        surviving = cur.fetchall()
    assert surviving == []


def test_the_retired_rule_and_data_quality_tables_no_longer_exist(db_connection):
    with db_connection.cursor() as cur:
        cur.execute(TABLES_NAMED_SQL, (list(RETIRED_RULE_TABLES),))
        surviving = cur.fetchall()
    assert surviving == []


def test_the_legacy_platform_booleans_no_longer_exist_on_library_entries(db_connection):
    with db_connection.cursor() as cur:
        cur.execute(LEGACY_PLATFORM_COLUMNS_SQL)
        surviving = cur.fetchall()
    assert surviving == []


def test_the_dead_columns_the_debt_inventory_named_no_longer_exist(db_connection):
    with db_connection.cursor() as cur:
        cur.execute(DEAD_COLUMNS_SQL)
        surviving = cur.fetchall()
    assert surviving == []


def test_games_content_kind_rejects_a_value_outside_the_closed_vocabulary(db_connection):
    title = new_game_title()
    row = (title, title.lower(), lowercase_token())
    with pytest.raises(psycopg_errors.CheckViolation), db_connection.cursor() as cur:
        cur.execute(INSERT_GAME_OF_KIND_SQL, row)


def test_games_content_kind_accepts_every_documented_kind_and_null(db_connection):
    title_prefix = lowercase_token()
    titles = {kind: title_prefix + lowercase_token() for kind in (*CONTENT_KINDS, None)}
    with db_connection.cursor() as cur:
        cur.executemany(
            INSERT_GAME_OF_KIND_SQL,
            [(title, title, kind) for kind, title in titles.items()],
        )
        cur.execute(COUNT_GAMES_TITLED_LIKE_SQL, (SEARCH_PATTERN.format(title_prefix),))
        (count,) = cur.fetchone()
    assert count == len(titles)


def test_psn_catalog_cache_carries_the_price_and_concept_type_columns(db_connection):
    with db_connection.cursor() as cur:
        cur.execute(CATALOG_COLUMNS_NAMED_SQL, (list(PRICE_AND_CONCEPT_COLUMNS),))
        columns = {row[0] for row in cur.fetchall()}
    assert columns == PRICE_AND_CONCEPT_COLUMNS


def test_the_media_ceilings_are_seeded_for_the_three_disc_and_card_platforms_only(db_connection):
    with db_connection.cursor() as cur:
        cur.execute(MEDIA_CEILINGS_SQL)
        rows = cur.fetchall()
    assert [(platform, float(ceiling)) for platform, ceiling in rows] == SEEDED_MEDIA_CEILINGS_GB


def test_game_download_sizes_rejects_a_non_positive_size(db_connection, seeded_user_and_game):
    _user_sub, game_id = seeded_user_and_game
    with pytest.raises(psycopg_errors.CheckViolation), db_connection.cursor() as cur:
        cur.execute(
            INSERT_DOWNLOAD_SIZE_SQL,
            (game_id, ConsolePlatform.PS3, NOTHING),
        )


def test_job_runs_accepts_the_psn_credential_rejected_error_code(db_connection):
    run_id = str(uuid.uuid4())
    with db_connection.cursor() as cur:
        cur.execute(
            INSERT_CODED_JOB_RUN_SQL,
            (run_id, JOB_KIND_ENRICHMENT, JOB_STATUS_FAILED, PSN_CREDENTIAL_REJECTED),
        )
        cur.execute(JOB_RUN_ERROR_CODE_SQL, (run_id,))
        (stored,) = cur.fetchone()
    assert stored == PSN_CREDENTIAL_REJECTED


def test_edition_ranks_are_seeded_with_the_base_edition_ranking_first(db_connection):
    with db_connection.cursor() as cur:
        cur.execute(EDITION_RANKS_SQL)
        base_edition, *other_editions = cur.fetchall()
    assert base_edition == SEEDED_BASE_EDITION_RANK
    assert all(rank > 0 for keyword, rank in other_editions)


def test_public_collections_containing_a_game_list_exactly_the_public_one(db_connection, seeded_user_and_game):
    user_sub, game_id = seeded_user_and_game
    definition_ids = {visibility: str(uuid.uuid4()) for visibility in VISIBILITIES}
    with db_connection.cursor() as cur:
        cur.executemany(
            INSERT_SHARED_DEFINITION_SQL,
            [
                (definition_id, user_sub, new_game_title(), FILTER_LIST_KIND, visibility, uuid.uuid4().hex)
                for visibility, definition_id in definition_ids.items()
            ],
        )
        cur.executemany(
            INSERT_DEFINITION_ITEM_SQL,
            [(definition_id, game_id, new_small_count()) for definition_id in definition_ids.values()],
        )
        cur.execute(PUBLIC_COLLECTIONS_CONTAINING_SQL, (game_id, new_positive_count()))
        listed = [str(row[0]) for row in cur.fetchall()]
        cur.execute(PUBLIC_COLLECTIONS_CONTAINING_COUNT_SQL, (game_id,))
        (total,) = cur.fetchone()
    assert listed == [definition_ids[VISIBILITY_PUBLIC]]
    assert total == len(listed)


def test_a_store_hit_reachable_only_through_a_walked_product_id_links_without_a_second_games_row(db_connection):
    game_id = str(uuid.uuid4())
    title_id = new_ps4_title_id()
    store_product_id = new_store_product_id(title_id)
    concept_id = new_concept_id()
    stored_title = new_game_title()
    with db_connection.cursor() as cur:
        cur.execute(
            INSERT_GAME_SQL,
            (game_id, stored_title, stored_title.lower()),
        )
        cur.execute(
            INSERT_WALKED_TITLE_SQL,
            (title_id, game_id, store_product_id),
        )
        cur.execute(COUNT_GAMES_SQL)
        (games_before,) = cur.fetchone()

        cur.execute(RESOLVE_STORE_IDS_SQL, ([concept_id, store_product_id],))
        resolved = {row[0]: row[1] for row in cur.fetchall() if row[1] is not None}
        assert resolved == {store_product_id: uuid.UUID(game_id)}

        cur.execute(LINK_STORE_CONCEPT_SQL, (concept_id, game_id, store_product_id))

        cur.execute(COUNT_GAMES_SQL)
        (games_after,) = cur.fetchone()
        cur.execute(CONCEPT_GAME_SQL, (concept_id,))
        (linked_game_id,) = cur.fetchone()
    assert games_after == games_before
    assert linked_game_id == uuid.UUID(game_id)


def test_the_two_ps_plus_categories_are_seeded_with_their_reporting_name_prefixes(db_connection):
    with db_connection.cursor() as cur:
        cur.execute(CATEGORY_PREFIXES_SQL)
        rows = cur.fetchall()
    assert rows == SEEDED_REPORTING_NAME_PREFIXES


def test_reward_membership_type_is_derived_from_the_stored_entitlement_payload(db_connection, seeded_user_and_game):
    user_sub, _game_id = seeded_user_and_game
    pull_id = str(uuid.uuid4())
    bought_entitlement_id = token_from_first_half_of_alphabet()
    plus_entitlement_id = token_from_second_half_of_alphabet()
    with db_connection.cursor() as cur:
        cur.execute(
            INSERT_PULL_SQL,
            (pull_id, user_sub, LIVE_PULL_SOURCE, new_small_count()),
        )
        cur.execute(
            INSERT_TWO_SNAPSHOTS_SQL,
            (
                user_sub,
                pull_id,
                plus_entitlement_id,
                json.dumps(PS_PLUS_REWARD_PAYLOAD),
                user_sub,
                pull_id,
                bought_entitlement_id,
                json.dumps({}),
            ),
        )
        cur.execute(
            REWARD_MEMBERSHIP_TYPES_SQL,
            (user_sub,),
        )
        rows = cur.fetchall()
    assert rows == [(bought_entitlement_id, None), (plus_entitlement_id, PS_PLUS_REWARD_MEMBERSHIP_TYPE)]


def _plant_ps_plus_walk(cur, category_id, *, started_at, completed_at):
    walk_id = str(uuid.uuid4())
    cur.execute(
        INSERT_WALK_SQL,
        (walk_id, category_id, started_at, completed_at, new_small_count()),
    )
    return walk_id


def _plant_ps_plus_membership(cur, category_id, walk_id, *, title_id, first_seen_at, left_at=None):
    cur.execute(
        INSERT_MEMBERSHIP_SQL,
        (
            title_id,
            category_id,
            new_store_product_id(title_id),
            walk_id,
            walk_id,
            first_seen_at,
            first_seen_at,
            left_at,
            json.dumps({}),
        ),
    )


def _extra_category_id(cur):
    cur.execute(EXTRA_CATEGORY_SQL)
    (category_id,) = cur.fetchone()
    return category_id


def test_ps_plus_unclaimed_excludes_a_title_the_caller_actively_holds(db_connection, seeded_user_and_game):
    user_sub, game_id = seeded_user_and_game
    held_title_id, unclaimed_title_id = new_ps4_title_id(), new_ps4_title_id()
    with db_connection.cursor() as cur:
        category_id = _extra_category_id(cur)
        walked_at = new_utc_instant()
        walk_id = _plant_ps_plus_walk(cur, category_id, started_at=walked_at, completed_at=walked_at)
        _plant_ps_plus_membership(cur, category_id, walk_id, title_id=held_title_id, first_seen_at=walked_at)
        _plant_ps_plus_membership(cur, category_id, walk_id, title_id=unclaimed_title_id, first_seen_at=walked_at)
        cur.execute(
            INSERT_TITLED_ENTRY_SQL,
            (user_sub, game_id, lowercase_token(), held_title_id),
        )
        cur.execute(UNCLAIMED_SQL, (user_sub,))
        rows = cur.fetchall()
    assert [row[0] for row in rows] == [unclaimed_title_id]


def test_ps_plus_leaving_reports_a_departed_title_only_when_the_caller_got_it_through_ps_plus(
    db_connection, seeded_user_and_game
):
    user_sub, _game_id = seeded_user_and_game
    plus_title_id, bought_title_id = new_ps4_title_id(), new_ps4_title_id()
    pull_id = str(uuid.uuid4())
    with db_connection.cursor() as cur:
        category_id = _extra_category_id(cur)
        first_walked_at = new_utc_instant()
        second_walked_at = first_walked_at + new_short_interval()
        first_walk = _plant_ps_plus_walk(cur, category_id, started_at=first_walked_at, completed_at=first_walked_at)
        _plant_ps_plus_walk(cur, category_id, started_at=second_walked_at, completed_at=second_walked_at)
        _plant_ps_plus_membership(
            cur,
            category_id,
            first_walk,
            title_id=plus_title_id,
            first_seen_at=first_walked_at,
            left_at=second_walked_at,
        )
        _plant_ps_plus_membership(
            cur,
            category_id,
            first_walk,
            title_id=bought_title_id,
            first_seen_at=first_walked_at,
            left_at=second_walked_at,
        )
        cur.execute(
            INSERT_PULL_SQL,
            (pull_id, user_sub, LIVE_PULL_SOURCE, new_small_count()),
        )
        cur.execute(
            INSERT_TWO_TITLED_SNAPSHOTS_SQL,
            (
                user_sub,
                pull_id,
                lowercase_token(),
                plus_title_id,
                json.dumps(PS_PLUS_REWARD_PAYLOAD),
                user_sub,
                pull_id,
                lowercase_token(),
                bought_title_id,
                json.dumps({}),
            ),
        )
        cur.execute(CATEGORY_WALK_STATE_SQL)
        ((since,),) = [
            previous for walked, _tier, _latest, _products, *previous in cur.fetchall() if walked == category_id
        ]
        cur.execute(LEAVING_SQL, (since, user_sub, PS_PLUS_REWARD_MEMBERSHIP_TYPE))
        rows = cur.fetchall()
    assert since is not None
    assert [row[0] for row in rows] == [plus_title_id]


def test_ps_plus_lapsed_reports_an_inactive_ps_plus_entitlement_once_per_title(db_connection, seeded_user_and_game):
    user_sub, _game_id = seeded_user_and_game
    lapsed_title_id = new_ps4_title_id()
    pull_id = str(uuid.uuid4())
    with db_connection.cursor() as cur:
        cur.execute(
            INSERT_PULL_SQL,
            (pull_id, user_sub, LIVE_PULL_SOURCE, new_small_count()),
        )
        cur.executemany(
            INSERT_INACTIVE_SNAPSHOT_SQL,
            [
                (
                    user_sub,
                    pull_id,
                    entitlement_id,
                    lapsed_title_id,
                    json.dumps(PS_PLUS_REWARD_PAYLOAD),
                )
                for entitlement_id in (lowercase_token(), lowercase_token())
            ],
        )
        cur.execute(LAPSED_SQL, (user_sub, PS_PLUS_REWARD_MEMBERSHIP_TYPE))
        rows = cur.fetchall()
    assert [row[0] for row in rows] == [lapsed_title_id]


def test_game_enrichment_genre_id_rejects_orphan_fk(db_connection, seeded_user_and_game):
    _user_sub, game_id = seeded_user_and_game
    with pytest.raises(psycopg_errors.ForeignKeyViolation), db_connection.cursor() as cur:
        cur.execute(
            INSERT_GENRE_LINK_SQL,
            (game_id, str(uuid.uuid4())),
        )


def test_user_consoles_rejects_a_platform_outside_the_platforms_table(db_connection, seeded_user_and_game):
    user_sub, _game_id = seeded_user_and_game
    row = (user_sub, new_game_title(), lowercase_token(), new_size_gb())
    with pytest.raises(psycopg_errors.ForeignKeyViolation), db_connection.cursor() as cur:
        cur.execute(INSERT_UNNUMBERED_CONSOLE_SQL, row)


def test_collection_definitions_rejects_invalid_visibility(db_connection, seeded_user_and_game):
    user_sub, _game_id = seeded_user_and_game
    row = (user_sub, new_game_title(), FILTER_LIST_KIND, lowercase_token())
    with pytest.raises(psycopg_errors.CheckViolation), db_connection.cursor() as cur:
        cur.execute(INSERT_VISIBLE_DEFINITION_SQL, row)


def test_collection_definitions_share_slug_is_unique(db_connection, seeded_user_and_game):
    user_sub, _game_id = seeded_user_and_game
    shared_slug = new_share_slug()
    with db_connection.cursor() as cur:
        cur.execute(
            INSERT_SLUGGED_DEFINITION_SQL,
            (user_sub, new_game_title(), FILTER_LIST_KIND, shared_slug),
        )
    second_row = (user_sub, new_game_title(), FILTER_LIST_KIND, shared_slug)
    with pytest.raises(psycopg_errors.UniqueViolation), db_connection.cursor() as cur:
        cur.execute(
            INSERT_SLUGGED_DEFINITION_SQL,
            second_row,
        )


def test_deleting_a_console_untargets_its_collections_rather_than_deleting_them(db_connection, seeded_user_and_game):
    user_sub, _game_id = seeded_user_and_game
    console_id = str(uuid.uuid4())
    with db_connection.cursor() as cur:
        cur.execute(
            INSERT_CONSOLE_SQL,
            (console_id, user_sub, new_game_title(), ConsolePlatform.PS5, new_size_gb()),
        )
        cur.execute(
            INSERT_TARGETED_DEFINITION_SQL,
            (user_sub, new_game_title(), FILTER_LIST_KIND, new_share_slug(), console_id),
        )
        definition_id = cur.fetchone()[0]

        cur.execute(DELETE_CONSOLE_SQL, (console_id,))

        cur.execute(
            INSTALL_TARGET_SQL,
            (definition_id,),
        )
        surviving = cur.fetchall()

    assert surviving == [(None,)]


def test_an_install_target_that_is_no_console_is_rejected_so_the_set_null_above_is_not_vacuous(
    db_connection, seeded_user_and_game
):
    user_sub, _game_id = seeded_user_and_game
    row = (user_sub, new_game_title(), FILTER_LIST_KIND, new_share_slug(), str(uuid.uuid4()))
    with pytest.raises(psycopg_errors.ForeignKeyViolation), db_connection.cursor() as cur:
        cur.execute(
            INSERT_TARGETED_DEFINITION_WITHOUT_ID_SQL,
            row,
        )


def test_the_real_item_projection_reports_install_state_against_the_target_console(db_connection, seeded_user_and_game):
    user_sub, installed_game = seeded_user_and_game
    console_id, absent_game, definition_id = str(uuid.uuid4()), str(uuid.uuid4()), None
    absent_title = new_game_title()
    installed_rank = new_small_count()
    with db_connection.cursor() as cur:
        cur.execute(
            INSERT_GAME_SQL,
            (absent_game, absent_title, absent_title.lower()),
        )
        cur.execute(
            INSERT_CONSOLE_SQL,
            (console_id, user_sub, new_game_title(), ConsolePlatform.PS5, new_size_gb()),
        )
        cur.execute(
            INSERT_TARGETED_DEFINITION_SQL,
            (user_sub, new_game_title(), FILTER_LIST_KIND, new_share_slug(), console_id),
        )
        definition_id = cur.fetchone()[0]
        cur.executemany(
            INSERT_DEFINITION_ITEM_SQL,
            [(definition_id, installed_game, installed_rank), (definition_id, absent_game, installed_rank + 1)],
        )
        cur.execute(
            INSERT_INSTALLED_GAME_SQL,
            (console_id, installed_game),
        )

        cur.execute(LIST_DEFINITION_ITEMS_SQL, (definition_id,))
        items = [_item(row) for row in cur.fetchall()]

    assert [item.installed_on_target for item in items] == [True, False]


def test_the_item_projection_reports_no_install_state_when_a_collection_targets_no_console(
    db_connection, seeded_user_and_game
):
    user_sub, game_id = seeded_user_and_game
    with db_connection.cursor() as cur:
        cur.execute(
            INSERT_UNTARGETED_DEFINITION_SQL,
            (user_sub, new_game_title(), FILTER_LIST_KIND, new_share_slug()),
        )
        definition_id = cur.fetchone()[0]
        cur.execute(
            INSERT_DEFINITION_ITEM_SQL,
            (definition_id, game_id, new_small_count()),
        )
        cur.execute(LIST_DEFINITION_ITEMS_SQL, (definition_id,))
        items = [_item(row) for row in cur.fetchall()]

    assert [item.installed_on_target for item in items] == [None]


def test_game_measured_sizes_upserts_per_game_and_platform(db_connection, seeded_user_and_game):
    user_sub, game_id = seeded_user_and_game
    first_size_gb = new_size_gb()
    second_size_gb = new_size_gb()
    with db_connection.cursor() as cur:
        cur.execute(UPSERT_MEASURED_SIZE_SQL, (game_id, ConsolePlatform.PS5, first_size_gb, user_sub))
        cur.execute(UPSERT_MEASURED_SIZE_SQL, (game_id, ConsolePlatform.PS5, second_size_gb, user_sub))
        cur.execute(
            MEASURED_SIZE_TOTALS_SQL,
            (game_id, ConsolePlatform.PS5),
        )
        count, size_gb = cur.fetchone()
    assert count == ONE_ROW
    assert float(size_gb) == second_size_gb


def test_game_measured_sizes_recorded_by_survives_contributor_deletion(db_connection, seeded_user_and_game):
    user_sub, game_id = seeded_user_and_game
    measured_size_gb = new_size_gb()
    with db_connection.cursor() as cur:
        cur.execute(
            INSERT_MEASURED_SIZE_SQL,
            (game_id, ConsolePlatform.PS5, measured_size_gb, user_sub),
        )
        cur.execute(DELETE_USER_SQL, (user_sub,))
        cur.execute(
            MEASURED_SIZE_SQL,
            (game_id, ConsolePlatform.PS5),
        )
        size_gb, recorded_by = cur.fetchone()
    assert float(size_gb) == measured_size_gb
    assert recorded_by is None


def test_job_runs_rejects_invalid_status(db_connection):
    row = (str(uuid.uuid4()), JOB_KIND_LIBRARY_REFRESH, lowercase_token())
    with pytest.raises(psycopg_errors.CheckViolation), db_connection.cursor() as cur:
        cur.execute(INSERT_JOB_RUN_SQL, row)


def test_job_runs_accepts_the_cancelled_status(db_connection):
    cancelled_run_id = str(uuid.uuid4())
    with db_connection.cursor() as cur:
        cur.execute(
            INSERT_JOB_RUN_SQL,
            (cancelled_run_id, JOB_KIND_ENRICHMENT, JOB_STATUS_CANCELLED),
        )
        cur.execute(JOB_RUN_STATUS_SQL, (cancelled_run_id,))
        (status,) = cur.fetchone()
    assert status == JOB_STATUS_CANCELLED


def test_the_python_platform_vocabulary_matches_the_platforms_table(db_connection):
    with db_connection.cursor() as cur:
        cur.execute(ACTIVE_PLATFORMS_SQL)
        stored = tuple(row[0] for row in cur.fetchall())
    assert stored == CONSOLE_PLATFORM_IDS


def _check_constraint_members(cur, table, column):
    cur.execute(
        CHECK_CONSTRAINTS_SQL,
        (table, CLOSED_SET_DEFINITION.format(column=column)),
    )
    ((definition,),) = cur.fetchall()
    return set(re.findall(CLOSED_SET_MEMBER, definition))


def test_the_python_ps_plus_tier_vocabulary_matches_the_categories_check_constraint(db_connection):
    with db_connection.cursor() as cur:
        stored = _check_constraint_members(cur, *TIER_COLUMN)
    assert stored == set(PsPlusTier)


def test_the_python_walk_stopped_reason_vocabulary_matches_the_walks_check_constraint(db_connection):
    with db_connection.cursor() as cur:
        stored = _check_constraint_members(cur, *STOPPED_REASON_COLUMN)
    assert stored == set(WalkStoppedReason)


def _insert_game_linked_to_concept(cur, game_id: str, concept_id: str, product_id: str | None) -> None:
    title = new_game_title()
    cur.execute(
        INSERT_GAME_SQL,
        (game_id, title, title.lower()),
    )
    cur.execute(LINK_STORE_CONCEPT_SQL, (concept_id, game_id, product_id))


def test_two_games_can_share_a_concept_but_one_game_links_a_concept_once(db_connection):
    concept_id = new_concept_id()
    game_ids = [str(uuid.uuid4()), str(uuid.uuid4())]
    with db_connection.cursor() as cur:
        _insert_game_linked_to_concept(cur, game_ids[0], concept_id, None)
        _insert_game_linked_to_concept(cur, game_ids[1], concept_id, None)
        cur.execute(COUNT_CONCEPT_GAMES_SQL, (concept_id,))
        (linked,) = cur.fetchone()
    assert linked == len(game_ids)
    with pytest.raises(psycopg_errors.UniqueViolation), db_connection.cursor() as cur:
        cur.execute(
            INSERT_CONCEPT_LINK_SQL,
            (concept_id, game_ids[0], None),
        )


def test_a_concept_shared_by_two_products_resolves_only_through_the_product_id(db_connection):
    concept_id = new_concept_id()
    product_ids = [new_store_product_id(), new_store_product_id()]
    game_ids = [str(uuid.uuid4()), str(uuid.uuid4())]
    with db_connection.cursor() as cur:
        _insert_game_linked_to_concept(cur, game_ids[0], concept_id, product_ids[0])
        _insert_game_linked_to_concept(cur, game_ids[1], concept_id, product_ids[1])
        cur.execute(RESOLVE_STORE_IDS_SQL, ([concept_id, product_ids[1]],))
        resolved = {row[0]: row[1] for row in cur.fetchall()}
    assert resolved == {concept_id: None, product_ids[1]: uuid.UUID(game_ids[1])}


def test_a_name_override_names_one_product_under_a_concept_and_needs_no_linked_concept(db_connection):
    concept_id = new_concept_id()
    product_ids = [new_store_product_id(), new_store_product_id()]
    with db_connection.cursor() as cur:
        cur.executemany(
            INSERT_PRODUCT_NAME_OVERRIDE_SQL,
            [(concept_id, product_id, new_game_title(), new_game_title()) for product_id in product_ids],
        )
        cur.execute(COUNT_NAME_OVERRIDES_SQL, (concept_id,))
        (overrides,) = cur.fetchone()
    assert overrides == len(product_ids)
    second_override_name = new_game_title()
    second_reason = new_game_title()
    with pytest.raises(psycopg_errors.UniqueViolation), db_connection.cursor() as cur:
        cur.execute(INSERT_PRODUCT_NAME_OVERRIDE_SQL, (concept_id, product_ids[0], second_override_name, second_reason))


def test_a_name_override_must_name_a_product(db_connection):
    concept_id = new_concept_id()
    override_name = new_game_title()
    reason = new_game_title()
    with pytest.raises(psycopg_errors.NotNullViolation), db_connection.cursor() as cur:
        cur.execute(
            INSERT_NAME_OVERRIDE_WITHOUT_PRODUCT_SQL,
            (concept_id, override_name, reason),
        )


def test_library_entry_platforms_rejects_a_platform_outside_the_platforms_table(db_connection, seeded_user_and_game):
    user_sub, game_id = seeded_user_and_game
    with db_connection.cursor() as cur:
        cur.execute(
            INSERT_SOURCED_ENTRY_SQL,
            (user_sub, game_id, MANUAL_SOURCE),
        )
    row = (user_sub, game_id, lowercase_token())
    with pytest.raises(psycopg_errors.ForeignKeyViolation), db_connection.cursor() as cur:
        cur.execute(INSERT_ENTRY_PLATFORM_SQL, row)


def test_psn_catalog_cache_raw_defaults_to_an_empty_object_rather_than_null(db_connection):
    title_id = new_ps4_title_id()
    with db_connection.cursor() as cur:
        cur.execute(INSERT_BARE_CATALOG_ROW_SQL, (title_id,))
        cur.execute(CATALOG_PAYLOAD_SQL, (title_id,))
        (raw,) = cur.fetchone()
    assert raw == {}


def test_job_runs_accepts_the_abandoned_error_code(db_connection):
    reaped_run_id = str(uuid.uuid4())
    with db_connection.cursor() as cur:
        cur.execute(
            INSERT_CODED_JOB_RUN_SQL,
            (reaped_run_id, JOB_KIND_LIBRARY_REFRESH, JOB_STATUS_FAILED, RUN_ABANDONED),
        )
        cur.execute(JOB_RUN_ERROR_CODE_SQL, (reaped_run_id,))
        (error_code,) = cur.fetchone()
    assert error_code == RUN_ABANDONED


def test_job_runs_rejects_an_error_code_outside_the_closed_vocabulary(db_connection):
    uncoded_run_id = str(uuid.uuid4())
    unknown_error_code = str(uuid.uuid4())
    with pytest.raises(psycopg_errors.CheckViolation), db_connection.cursor() as cur:
        cur.execute(
            INSERT_CODED_JOB_RUN_SQL,
            (uncoded_run_id, JOB_KIND_LIBRARY_REFRESH, JOB_STATUS_FAILED, unknown_error_code),
        )


def test_follows_rejects_self_follow(db_connection, seeded_user_and_game):
    user_sub, _game_id = seeded_user_and_game
    with pytest.raises(psycopg_errors.CheckViolation), db_connection.cursor() as cur:
        cur.execute(INSERT_FOLLOW_SQL, (user_sub, user_sub))


def test_follows_cascade_deletes_when_either_user_is_deleted(db_connection):
    follower_sub = str(uuid.uuid4())
    followed_sub = str(uuid.uuid4())
    with db_connection.cursor() as cur:
        cur.execute(INSERT_TWO_USERS_SQL, (follower_sub, followed_sub))
        cur.execute(INSERT_FOLLOW_SQL, (follower_sub, followed_sub))
        cur.execute(DELETE_USER_SQL, (follower_sub,))
        cur.execute(
            COUNT_FOLLOWS_SQL,
            (follower_sub, followed_sub),
        )
        (count,) = cur.fetchone()
    assert count == 0


def test_user_profiles_cascade_deletes_when_user_is_deleted(db_connection, seeded_user_and_game):
    user_sub, _game_id = seeded_user_and_game
    with db_connection.cursor() as cur:
        cur.execute(INSERT_PROFILE_SQL, (user_sub, True))
        cur.execute(DELETE_USER_SQL, (user_sub,))
        cur.execute(COUNT_PROFILES_SQL, (user_sub,))
        (count,) = cur.fetchone()
    assert count == 0


def _rows_owned_by(cur, table: str, user_sub: str) -> int:
    cur.execute(COUNT_OWNED_ROWS_SQL.format(table=table), (user_sub,))
    (count,) = cur.fetchone()
    return int(count)


def test_deleting_a_user_cascades_every_per_user_table(db_connection, seeded_user_and_game):
    user_sub, game_id = seeded_user_and_game
    pull_id = str(uuid.uuid4())
    console_id = str(uuid.uuid4())
    device_id = str(uuid.uuid4())
    definition_id = str(uuid.uuid4())
    run_id = str(uuid.uuid4())
    job_run_id = str(uuid.uuid4())
    entitlement_id = lowercase_token()

    with db_connection.cursor() as cur:
        cur.execute(
            INSERT_PULL_SQL,
            (pull_id, user_sub, LIVE_PULL_SOURCE, new_small_count()),
        )
        cur.execute(
            INSERT_SNAPSHOT_SQL,
            (user_sub, pull_id, entitlement_id, json.dumps({})),
        )
        cur.execute(
            INSERT_ENTRY_SQL,
            (user_sub, game_id, entitlement_id),
        )
        cur.execute(
            INSERT_EXCLUSION_SQL,
            (user_sub, game_id, lowercase_token()),
        )
        cur.execute(
            INSERT_CONSOLE_SQL,
            (console_id, user_sub, new_game_title(), ConsolePlatform.PS5, new_size_gb()),
        )
        cur.execute(INSERT_CONSOLE_INSTALL_SQL, (console_id, game_id))
        cur.execute(
            INSERT_STORAGE_DEVICE_SQL,
            (device_id, user_sub, console_id, new_game_title(), StorageDeviceKind.USB, new_size_gb()),
        )
        cur.execute(INSERT_DEVICE_INSTALL_SQL, (device_id, game_id))
        cur.execute(
            INSERT_MEASURED_SIZE_SQL,
            (game_id, ConsolePlatform.PS5, new_size_gb(), user_sub),
        )
        cur.execute(
            INSERT_DEFINITION_SQL,
            (definition_id, user_sub, new_game_title(), FILTER_LIST_KIND),
        )
        cur.execute(
            INSERT_DEFINITION_ITEM_SQL,
            (definition_id, game_id, new_small_count()),
        )
        cur.execute(
            INSERT_COLLECTION_FOLLOW_SQL,
            (user_sub, definition_id),
        )
        cur.execute(
            INSERT_COLLECTION_RUN_SQL,
            (run_id, user_sub, definition_id, json.dumps({})),
        )
        cur.execute(
            INSERT_RUN_ITEM_SQL,
            (run_id, game_id, True),
        )
        cur.execute(
            INSERT_USER_JOB_RUN_SQL,
            (job_run_id, JOB_KIND_LIBRARY_REFRESH, user_sub),
        )
        cur.execute(
            INSERT_ACTION_SQL,
            (user_sub, ACTION_ACCOUNT_DELETED),
        )

        cur.execute(DELETE_USER_SQL, (user_sub,))

        assert [table for table in USER_OWNED_TABLES if _rows_owned_by(cur, table, user_sub)] == []

        cur.execute(
            MEASURED_BY_SQL,
            (game_id, ConsolePlatform.PS5),
        )
        assert cur.fetchone()[0] is None

        cur.execute(COUNT_SNAPSHOTS_SQL, (pull_id,))
        assert cur.fetchone()[0] == 0
        cur.execute(COUNT_RUN_ITEMS_SQL, (run_id,))
        assert cur.fetchone()[0] == 0
        cur.execute(COUNT_DEFINITION_ITEMS_SQL, (definition_id,))
        assert cur.fetchone()[0] == 0
        cur.execute(COUNT_CONSOLE_INSTALLS_SQL, (console_id,))
        assert cur.fetchone()[0] == 0
        cur.execute(COUNT_DEVICE_INSTALLS_SQL, (device_id,))
        assert cur.fetchone()[0] == 0
        cur.execute(COUNT_COLLECTION_FOLLOWS_SQL, (definition_id,))
        assert cur.fetchone()[0] == 0

        cur.execute(COUNT_ACTIONS_SQL, (user_sub,))
        assert cur.fetchone() == (ONE_ROW,)


def test_deleting_a_console_detaches_its_storage_device_rather_than_deleting_it(db_connection, seeded_user_and_game):
    user_sub, game_id = seeded_user_and_game
    console_id = str(uuid.uuid4())
    device_id = str(uuid.uuid4())

    with db_connection.cursor() as cur:
        cur.execute(
            INSERT_CONSOLE_SQL,
            (console_id, user_sub, new_game_title(), ConsolePlatform.PS5, new_size_gb()),
        )
        cur.execute(
            INSERT_STORAGE_DEVICE_SQL,
            (device_id, user_sub, console_id, new_game_title(), StorageDeviceKind.USB, new_size_gb()),
        )
        cur.execute(INSERT_DEVICE_INSTALL_SQL, (device_id, game_id))

        cur.execute(DELETE_CONSOLE_SQL, (console_id,))

        cur.execute(DEVICE_CONSOLE_SQL, (device_id,))
        assert cur.fetchall() == [(None,)]

        cur.execute(DEVICE_INSTALL_SQL, (device_id, game_id))
        assert cur.fetchone() is not None


def test_storage_devices_installed_game_ids_reads_only_the_named_devices_installed_rows(
    db_connection, seeded_user_and_game
):
    user_sub, game_id = seeded_user_and_game
    console_id = str(uuid.uuid4())
    named_device_id = str(uuid.uuid4())
    unnamed_device_id = str(uuid.uuid4())
    uninstalled_game_id = str(uuid.uuid4())
    uninstalled_game_title = new_game_title()

    with db_connection.cursor() as cur:
        cur.execute(
            INSERT_GAME_SQL,
            (uninstalled_game_id, uninstalled_game_title, uninstalled_game_title.lower()),
        )
        cur.execute(
            INSERT_CONSOLE_SQL,
            (console_id, user_sub, new_game_title(), ConsolePlatform.PS5, new_size_gb()),
        )
        cur.execute(
            INSERT_TWO_STORAGE_DEVICES_SQL,
            (
                *(named_device_id, user_sub, console_id, new_game_title(), StorageDeviceKind.USB, new_size_gb()),
                *(unnamed_device_id, user_sub, console_id, new_game_title(), StorageDeviceKind.USB, new_size_gb()),
            ),
        )
        cur.execute(
            INSERT_TWO_INSTALLED_DEVICE_GAMES_SQL,
            (named_device_id, game_id, unnamed_device_id, game_id),
        )
        cur.execute(
            INSERT_UNINSTALLED_DEVICE_GAME_SQL,
            (named_device_id, uninstalled_game_id),
        )

        cur.execute(STORAGE_DEVICES_INSTALLED_GAME_IDS_SQL, ([named_device_id],))
        rows = cur.fetchall()

    assert [(str(device_id), str(installed_game_id)) for device_id, installed_game_id in rows] == [
        (named_device_id, game_id)
    ]


def test_library_exclusions_cascade_but_shared_catalog_survives(db_connection, seeded_user_and_game):
    user_sub, game_id = seeded_user_and_game
    with db_connection.cursor() as cur:
        cur.execute(
            INSERT_EXCLUSION_SQL,
            (user_sub, game_id, lowercase_token()),
        )
        cur.execute(DELETE_USER_SQL, (user_sub,))
        cur.execute(COUNT_GAME_SQL, (game_id,))
        assert cur.fetchone() == (ONE_ROW,)


def test_is_active_is_per_user_and_defaults_to_true(db_connection, seeded_user_and_game):
    user_a, game_id = seeded_user_and_game
    user_b = str(uuid.uuid4())
    with db_connection.cursor() as cur:
        cur.execute(INSERT_USER_SQL, (user_b,))
        cur.execute(
            INSERT_INACTIVE_ENTRY_SQL,
            (user_a, game_id),
        )
        cur.execute(
            INSERT_ENTRY_SQL,
            (user_b, game_id, lowercase_token()),
        )

        cur.execute(
            ENTRY_ACTIVITY_SQL,
            (game_id,),
        )
        rows = cur.fetchall()

    assert [(str(row[0]), row[1]) for row in rows] == [(user_a, False), (user_b, True)]


def test_set_trophy_match_accepts_a_no_match_result(db_connection, seeded_user_and_game):
    user_sub, game_id = seeded_user_and_game
    with db_connection.cursor() as cur:
        cur.execute(
            INSERT_ENTRY_SQL,
            (user_sub, game_id, lowercase_token()),
        )

        cur.execute(
            SET_TROPHY_MATCH_SQL,
            (None, None, None, None, user_sub, game_id),
        )

        cur.execute(
            UNMATCHED_ENTRY_SQL,
            (user_sub, game_id),
        )
        row = cur.fetchone()

    assert row == (None, None, None, True)


def test_set_trophy_match_accepts_a_confident_match_with_progress(db_connection, seeded_user_and_game):
    user_sub, game_id = seeded_user_and_game
    np_communication_id = new_np_communication_id()
    percent_completed = new_percent_completed()
    with db_connection.cursor() as cur:
        cur.execute(
            INSERT_ENTRY_SQL,
            (user_sub, game_id, lowercase_token()),
        )

        cur.execute(
            SET_TROPHY_MATCH_SQL,
            (np_communication_id, FUZZY_MATCH, percent_completed, percent_completed, user_sub, game_id),
        )

        cur.execute(
            MATCHED_ENTRY_SQL,
            (user_sub, game_id),
        )
        row = cur.fetchone()

    assert row == (np_communication_id, FUZZY_MATCH, percent_completed, True)


def test_account_action_log_accepts_followed_and_unfollowed_actions(db_connection, seeded_user_and_game):
    user_sub, _game_id = seeded_user_and_game
    actions = (ACTION_FOLLOWED, ACTION_UNFOLLOWED)
    with db_connection.cursor() as cur:
        cur.executemany(
            LOG_ACTION_SQL,
            [(user_sub, action, str(uuid.uuid4())) for action in actions],
        )
        cur.execute(COUNT_ACTIONS_SQL, (user_sub,))
        (count,) = cur.fetchone()
    assert count == len(actions)


def test_account_action_log_accepts_enrichment_key_rejected_action(db_connection, seeded_user_and_game):
    user_sub, _game_id = seeded_user_and_game
    with db_connection.cursor() as cur:
        cur.execute(
            LOG_ACTION_SQL,
            (user_sub, ACTION_ENRICHMENT_KEY_REJECTED, new_genre_name()),
        )
        cur.execute(COUNT_ACTIONS_SQL, (user_sub,))
        (count,) = cur.fetchone()
    assert count == ONE_ROW


def test_account_action_log_accepts_the_friend_request_sent_and_chat_group_renamed_actions(
    db_connection, seeded_user_and_game
):
    user_sub, _game_id = seeded_user_and_game
    actions = (ACTION_FRIEND_REQUEST_SENT, ACTION_CHAT_GROUP_RENAMED)
    with db_connection.cursor() as cur:
        cur.executemany(
            LOG_ACTION_SQL,
            [(user_sub, action, new_genre_name()) for action in actions],
        )
        cur.execute(COUNT_ACTIONS_SQL, (user_sub,))
        (count,) = cur.fetchone()
    assert count == len(actions)


def test_user_enrichment_keys_rejected_at_columns_round_trip(db_connection, seeded_user_and_game):
    user_sub, _game_id = seeded_user_and_game
    with db_connection.cursor() as cur:
        cur.execute(
            INSERT_ENRICHMENT_KEY_SQL,
            (user_sub, new_opaque_token().encode()),
        )
        cur.execute(REJECT_RAWG_KEY_SQL, (user_sub,))
        cur.execute(
            KEY_REJECTIONS_SQL,
            (user_sub,),
        )
        rawg_rejected_at, opencritic_rejected_at = cur.fetchone()
    assert rawg_rejected_at is not None
    assert opencritic_rejected_at is None


def test_curation_rule_tables_are_seeded(db_connection):
    with db_connection.cursor() as cur:
        cur.execute(COUNT_FRANCHISE_RULES_SQL)
        (franchise_rule_count,) = cur.fetchone()
        cur.execute(COUNT_PUBLISHER_TIERS_SQL)
        (publisher_tier_count,) = cur.fetchone()
        cur.execute(COUNT_GENRES_SQL)
        (genre_count,) = cur.fetchone()
        cur.execute(FRANCHISE_OF_PATTERN_SQL, (SEEDED_FRANCHISE_PATTERN,))
        (call_of_duty_franchise,) = cur.fetchone()
    assert franchise_rule_count > 0
    assert publisher_tier_count > 0
    assert genre_count > 0
    assert call_of_duty_franchise == SEEDED_FRANCHISE


def test_no_email_or_npsso_columns_anywhere(db_connection):
    with db_connection.cursor() as cur:
        cur.execute(
            COLUMNS_NAMED_LIKE_SQL,
            PERSONAL_DATA_COLUMN_PATTERNS,
        )
        offending = cur.fetchall()
    assert offending == []


def test_collection_definitions_filter_predicate_defaults_to_null(db_connection, seeded_user_and_game):
    user_sub, _game_id = seeded_user_and_game
    with db_connection.cursor() as cur:
        cur.execute(
            INSERT_UNSHARED_DEFINITION_SQL,
            (user_sub, new_game_title(), FILTER_LIST_KIND),
        )
        cur.execute(FILTER_PREDICATE_SQL, (user_sub,))
        (filter_predicate,) = cur.fetchone()
    assert filter_predicate is None


def test_collection_definitions_filter_predicate_round_trips_as_jsonb(db_connection, seeded_user_and_game):
    user_sub, _game_id = seeded_user_and_game
    predicate = predicate_to_dict(
        Or(
            nodes=(
                GenreIn(values=(new_genre_name(), new_genre_name())),
                And(nodes=(GenreIn(values=(new_genre_name(),)), TierIn(values=(new_genre_name(),)))),
            )
        )
    )
    with db_connection.cursor() as cur:
        cur.execute(
            INSERT_FILTERED_DEFINITION_SQL,
            (user_sub, new_game_title(), FILTER_LIST_KIND, json.dumps(predicate)),
        )
        cur.execute(FILTER_PREDICATE_SQL, (user_sub,))
        (filter_predicate,) = cur.fetchone()
    assert filter_predicate == predicate


def apply_rematch(cur):
    cur.execute(REMATCH_APOSTROPHES_MIGRATION.read_bytes())


def seed_possessive_game(cur, *, apostrophe, rawg_enriched, opencritic_enriched):
    game_id = str(uuid.uuid4())
    title = f"{new_game_title()}{apostrophe}{new_game_title()}"
    cur.execute(
        INSERT_GAME_SQL,
        (game_id, title, title.lower()),
    )
    cur.execute(
        INSERT_ATTEMPTED_ENRICHMENT_SQL,
        (game_id, rawg_enriched, opencritic_enriched, new_utc_instant()),
    )
    return game_id


def rawg_payload(marker):
    return json.dumps({RAWG_SLUG_KEY: marker})


def test_rematch_rekeys_a_stale_rawg_cache_row_and_keeps_its_payload(db_connection):
    stale_key = f"{lowercase_token()}{TYPOGRAPHIC_APOSTROPHE}{lowercase_token()}"
    fresh_key = stale_key.replace(TYPOGRAPHIC_APOSTROPHE, ASCII_APOSTROPHE)
    rawg_game_id = new_rawg_game_id()
    payload = rawg_payload(uuid.uuid4().hex)
    with db_connection.cursor() as cur:
        cur.execute(
            INSERT_RAWG_ROW_SQL,
            (stale_key, rawg_game_id, payload),
        )
        apply_rematch(cur)
        cur.execute(
            RAWG_ROWS_UNDER_TWO_KEYS_SQL,
            (stale_key, fresh_key),
        )
        surviving = cur.fetchall()
    assert surviving == [(fresh_key, rawg_game_id, json.loads(payload))]


def test_rematch_leaves_an_already_normalized_rawg_cache_row_untouched(db_connection):
    fresh_key = f"{lowercase_token()}{ASCII_APOSTROPHE}{lowercase_token()}"
    rawg_game_id = new_rawg_game_id()
    with db_connection.cursor() as cur:
        cur.execute(
            INSERT_RAWG_ROW_SQL,
            (fresh_key, rawg_game_id, rawg_payload(uuid.uuid4().hex)),
        )
        cur.execute(RAWG_FETCHED_AT_SQL, (fresh_key,))
        (before,) = cur.fetchone()
        apply_rematch(cur)
        cur.execute(
            RAWG_ROW_AGE_SQL,
            (fresh_key,),
        )
        after = cur.fetchone()
    assert after == (fresh_key, rawg_game_id, before)


def test_rematch_lets_a_colliding_stale_positive_replace_the_cached_miss_it_lands_on(db_connection):
    stale_key = f"{lowercase_token()}{TYPOGRAPHIC_APOSTROPHE}{lowercase_token()}"
    fresh_key = stale_key.replace(TYPOGRAPHIC_APOSTROPHE, ASCII_APOSTROPHE)
    rawg_game_id = new_rawg_game_id()
    payload = rawg_payload(uuid.uuid4().hex)
    with db_connection.cursor() as cur:
        cur.execute(INSERT_RAWG_MISS_SQL, (fresh_key,))
        cur.execute(
            INSERT_RAWG_ROW_SQL,
            (stale_key, rawg_game_id, payload),
        )
        apply_rematch(cur)
        cur.execute(
            RAWG_ROWS_UNDER_TWO_KEYS_SQL,
            (stale_key, fresh_key),
        )
        surviving = cur.fetchall()
    assert surviving == [(fresh_key, rawg_game_id, json.loads(payload))]


def test_rematch_never_lets_a_stale_cached_miss_overwrite_the_payload_it_lands_on(db_connection):
    stale_key = f"{lowercase_token()}{TYPOGRAPHIC_APOSTROPHE}{lowercase_token()}"
    fresh_key = stale_key.replace(TYPOGRAPHIC_APOSTROPHE, ASCII_APOSTROPHE)
    rawg_game_id = new_rawg_game_id()
    payload = rawg_payload(uuid.uuid4().hex)
    with db_connection.cursor() as cur:
        cur.execute(
            INSERT_RAWG_ROW_SQL,
            (fresh_key, rawg_game_id, payload),
        )
        cur.execute(INSERT_RAWG_MISS_SQL, (stale_key,))
        apply_rematch(cur)
        cur.execute(
            RAWG_ROWS_UNDER_TWO_KEYS_SQL,
            (stale_key, fresh_key),
        )
        surviving = cur.fetchall()
    assert surviving == [(fresh_key, rawg_game_id, json.loads(payload))]


def test_rematch_folds_two_stale_spellings_of_one_title_onto_a_single_surviving_row(db_connection):
    base = lowercase_token()
    suffix = lowercase_token()
    right_single_quote_key = f"{base}{TYPOGRAPHIC_APOSTROPHE}{suffix}"
    left_single_quote_key = f"{base}{SECOND_TYPOGRAPHIC_APOSTROPHE}{suffix}"
    fresh_key = f"{base}{ASCII_APOSTROPHE}{suffix}"
    rawg_game_id = new_rawg_game_id()
    payload = rawg_payload(uuid.uuid4().hex)
    with db_connection.cursor() as cur:
        cur.execute(
            INSERT_RAWG_MISS_SQL,
            (left_single_quote_key,),
        )
        cur.execute(
            INSERT_RAWG_ROW_SQL,
            (right_single_quote_key, rawg_game_id, payload),
        )
        apply_rematch(cur)
        cur.execute(
            RAWG_ROWS_UNDER_THREE_KEYS_SQL,
            (right_single_quote_key, left_single_quote_key, fresh_key),
        )
        surviving = cur.fetchall()
    assert surviving == [(fresh_key, rawg_game_id, json.loads(payload))]


def test_rematch_clears_the_tombstone_only_where_a_provider_actually_missed(db_connection):
    with db_connection.cursor() as cur:
        missed_id = seed_possessive_game(
            cur, apostrophe=TYPOGRAPHIC_APOSTROPHE, rawg_enriched=True, opencritic_enriched=False
        )
        matched_id = seed_possessive_game(
            cur, apostrophe=TYPOGRAPHIC_APOSTROPHE, rawg_enriched=True, opencritic_enriched=True
        )
        ascii_id = seed_possessive_game(cur, apostrophe=ASCII_APOSTROPHE, rawg_enriched=True, opencritic_enriched=False)
        apply_rematch(cur)
        cur.execute(
            UNATTEMPTED_ENRICHMENTS_SQL,
            (missed_id, matched_id, ascii_id),
        )
        re_enrolled = [str(row[0]) for row in cur.fetchall()]
    assert re_enrolled == [missed_id]


def test_rematch_is_a_no_op_on_a_second_application(db_connection):
    stale_key = f"{lowercase_token()}{TYPOGRAPHIC_APOSTROPHE}{lowercase_token()}"
    fresh_key = stale_key.replace(TYPOGRAPHIC_APOSTROPHE, ASCII_APOSTROPHE)
    with db_connection.cursor() as cur:
        cur.execute(
            INSERT_RAWG_ROW_SQL,
            (stale_key, new_rawg_game_id(), rawg_payload(uuid.uuid4().hex)),
        )
        apply_rematch(cur)
        cur.execute(
            RAWG_ROW_SQL,
            (fresh_key,),
        )
        after_first = cur.fetchone()
        apply_rematch(cur)
        cur.execute(
            RAWG_ROW_SQL,
            (fresh_key,),
        )
        after_second = cur.fetchone()
    assert after_first is not None
    assert after_second == after_first


class SharedCursor:
    def __init__(self, cursor):
        self._cursor = cursor

    async def __aenter__(self):
        return self

    async def __aexit__(self, *_exc_info):
        self._cursor.close()

    @property
    def rowcount(self):
        return self._cursor.rowcount

    async def execute(self, sql, params=None):
        self._cursor.execute(sql, params)

    async def fetchone(self):
        return self._cursor.fetchone()

    async def fetchall(self):
        return self._cursor.fetchall()


class SharedConnection:
    def __init__(self, connection):
        self._connection = connection

    async def __aenter__(self):
        return self

    async def __aexit__(self, *_exc_info):
        return None

    def cursor(self):
        return SharedCursor(self._connection.cursor())


class RolledBackPool:
    def __init__(self, connection):
        self._connection = connection

    def connection(self):
        return SharedConnection(self._connection)


def _seed_entry(connection, user_sub, *, is_active=True, content_kind=None, percent_completed=None):
    game_id, title = new_game_id(), new_game_title()
    with connection.cursor() as cur:
        cur.execute(INSERT_KIND_GAME_SQL, (game_id, title, title.lower(), content_kind))
        cur.execute(INSERT_CANDIDATE_ENTRY_SQL, (user_sub, game_id, is_active, lowercase_token(), percent_completed))
    return game_id


def _seed_console(connection, user_sub):
    console_id = new_console_id()
    with connection.cursor() as cur:
        cur.execute(INSERT_CONSOLE_SQL, (console_id, user_sub, new_game_title(), ConsolePlatform.PS5, new_size_gb()))
    return console_id


async def _candidate_ids(connection, user_sub, **filters):
    candidates = await CollectionsRepository(RolledBackPool(connection)).list_candidates(user_sub, **filters)
    return {candidate.game_id for candidate in candidates}


async def test_candidates_hold_an_inactive_entry_only_when_inactive_ones_are_asked_for(
    db_connection, seeded_user_and_game
):
    user_sub, _game_id = seeded_user_and_game
    active, inactive = _seed_entry(db_connection, user_sub), _seed_entry(db_connection, user_sub, is_active=False)

    assert await _candidate_ids(db_connection, user_sub) == {active}
    assert await _candidate_ids(db_connection, user_sub, include_inactive=True) == {active, inactive}


async def test_candidates_hold_a_non_game_only_when_non_games_are_asked_for(db_connection, seeded_user_and_game):
    user_sub, _game_id = seeded_user_and_game
    unclassified = _seed_entry(db_connection, user_sub)
    game = _seed_entry(db_connection, user_sub, content_kind=ContentKind.GAME)
    non_game = _seed_entry(db_connection, user_sub, content_kind=new_non_game_kind())

    assert await _candidate_ids(db_connection, user_sub) == {unclassified, game}
    assert await _candidate_ids(db_connection, user_sub, include_non_games=True) == {unclassified, game, non_game}


async def test_candidates_for_a_platform_are_the_entries_owned_on_it(db_connection, seeded_user_and_game):
    user_sub, _game_id = seeded_user_and_game
    owned_on_ps5, owned_on_ps4 = _seed_entry(db_connection, user_sub), _seed_entry(db_connection, user_sub)
    with db_connection.cursor() as cur:
        cur.execute(INSERT_ENTRY_PLATFORM_SQL, (user_sub, owned_on_ps5, ConsolePlatform.PS5))
        cur.execute(INSERT_ENTRY_PLATFORM_SQL, (user_sub, owned_on_ps4, ConsolePlatform.PS4))

    assert await _candidate_ids(db_connection, user_sub, platform=ConsolePlatform.PS5) == {owned_on_ps5}


async def test_candidates_leave_out_a_game_installed_on_a_named_console(db_connection, seeded_user_and_game):
    user_sub, _game_id = seeded_user_and_game
    installed, elsewhere = _seed_entry(db_connection, user_sub), _seed_entry(db_connection, user_sub)
    named_console, other_console = _seed_console(db_connection, user_sub), _seed_console(db_connection, user_sub)
    with db_connection.cursor() as cur:
        cur.execute(INSERT_INSTALLED_GAME_SQL, (named_console, installed))
        cur.execute(INSERT_INSTALLED_GAME_SQL, (other_console, elsewhere))

    assert await _candidate_ids(db_connection, user_sub, exclude_installed_on=[named_console]) == {elsewhere}


async def test_candidates_leave_out_a_hidden_game(db_connection, seeded_user_and_game):
    user_sub, _game_id = seeded_user_and_game
    shown, hidden = _seed_entry(db_connection, user_sub), _seed_entry(db_connection, user_sub)

    assert await LibraryRepository(RolledBackPool(db_connection)).hide_entry(user_sub, hidden)

    assert await _candidate_ids(db_connection, user_sub) == {shown}


async def test_a_completion_floor_keeps_only_the_entries_at_or_above_it(db_connection, seeded_user_and_game):
    user_sub, _game_id = seeded_user_and_game
    floor = new_percent_completed()
    at_floor = _seed_entry(db_connection, user_sub, percent_completed=floor)
    _seed_entry(db_connection, user_sub, percent_completed=new_percent_below(floor))
    _seed_entry(db_connection, user_sub)

    assert await _candidate_ids(db_connection, user_sub, min_percent_completed=floor) == {at_floor}


async def test_a_completion_floor_filters_nothing_for_a_user_with_no_trophy_data(db_connection, seeded_user_and_game):
    user_sub, _game_id = seeded_user_and_game
    unknown = _seed_entry(db_connection, user_sub)

    candidates = await _candidate_ids(db_connection, user_sub, min_percent_completed=new_percent_completed())

    assert candidates == {unknown}


async def test_a_share_slug_opens_every_definition_but_a_private_one(db_connection, seeded_user_and_game):
    user_sub, _game_id = seeded_user_and_game
    slugs = {visibility: new_opaque_token() for visibility in VISIBILITIES}
    with db_connection.cursor() as cur:
        cur.executemany(
            INSERT_SHARED_DEFINITION_SQL,
            [
                (new_definition_id(), user_sub, new_game_title(), FILTER_LIST_KIND, visibility, slug)
                for visibility, slug in slugs.items()
            ],
        )
    repository = CollectionsRepository(RolledBackPool(db_connection))

    opened = {visibility for visibility, slug in slugs.items() if await repository.get_definition_by_share_slug(slug)}

    assert opened == {VISIBILITY_UNLISTED, VISIBILITY_PUBLIC}


async def test_a_manual_entry_can_be_written_twice_and_deleted(db_connection, seeded_user_and_game):
    user_sub, game_id = seeded_user_and_game
    repository = LibraryRepository(RolledBackPool(db_connection))

    assert await repository.upsert_manual_entry(user_sub, game_id, platforms=[ConsolePlatform.PS4], owned_edition=None)
    assert await repository.upsert_manual_entry(user_sub, game_id, platforms=[ConsolePlatform.PS5], owned_edition=None)
    with db_connection.cursor() as cur:
        cur.execute(ENTRY_PLATFORMS_SQL, (user_sub, game_id))
        assert cur.fetchall() == [(ConsolePlatform.PS5,)]
    assert await repository.delete_manual_entry(user_sub, game_id)
    assert await repository.count_entries(user_sub) == 0


async def test_a_manual_write_or_delete_leaves_an_entry_psn_supplied_alone(db_connection, seeded_user_and_game):
    user_sub, _game_id = seeded_user_and_game
    supplied_by_psn = _seed_entry(db_connection, user_sub)
    repository = LibraryRepository(RolledBackPool(db_connection))

    written = await repository.upsert_manual_entry(
        user_sub, supplied_by_psn, platforms=[ConsolePlatform.PS5], owned_edition=new_game_title()
    )
    deleted = await repository.delete_manual_entry(user_sub, supplied_by_psn)

    assert (written, deleted) == (False, False)
    with db_connection.cursor() as cur:
        cur.execute(ENTRY_SOURCE_SQL, (user_sub, supplied_by_psn))
        assert cur.fetchall() == [(LIBRARY_SOURCE_PSN, None)]


async def test_clearing_trophy_progress_reaches_only_the_callers_entries(db_connection, seeded_user_and_game):
    user_sub, _game_id = seeded_user_and_game
    other_sub = new_identity_sub()
    with db_connection.cursor() as cur:
        cur.execute(INSERT_USER_SQL, (other_sub,))
    _seed_entry(db_connection, user_sub, percent_completed=new_percent_completed())
    _seed_entry(db_connection, user_sub)
    _seed_entry(db_connection, other_sub, percent_completed=new_percent_completed())

    cleared = await LibraryRepository(RolledBackPool(db_connection)).clear_trophy_progress(user_sub)

    collections = CollectionsRepository(RolledBackPool(db_connection))
    assert cleared == ONE_ROW
    assert not await collections.user_has_trophy_data(user_sub)
    assert await collections.user_has_trophy_data(other_sub)


async def test_relinking_without_an_account_id_keeps_the_stored_one(db_connection, seeded_user_and_game):
    user_sub, _game_id = seeded_user_and_game
    account_id = new_account_id()
    second_token = new_opaque_token().encode()
    repository = Repository(RolledBackPool(db_connection))
    await repository.upsert_link(user_sub, new_opaque_token().encode(), None, None, account_id)

    await repository.upsert_link(user_sub, second_token, None, None)

    link = await repository.get_link(user_sub)
    assert link is not None
    assert (link.psn_account_id, link.token_response_enc) == (account_id, second_token)
