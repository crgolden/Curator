from __future__ import annotations

from typing import Final

ACTIVE_PLATFORMS_SQL: Final = "SELECT platform_id FROM platforms WHERE active ORDER BY sort_order"
AVOID_SEQUENTIAL_SCANS_SQL: Final = "SET LOCAL enable_seqscan = off"
CATALOG_COLUMNS_NAMED_SQL: Final = """
    SELECT column_name FROM information_schema.columns WHERE table_name = 'psn_catalog_cache' AND column_name =
    ANY(%s)
"""
CATALOG_PAYLOAD_SQL: Final = "SELECT raw FROM psn_catalog_cache WHERE title_id = %s"
CATEGORY_PREFIXES_SQL: Final = "SELECT tier, reporting_name_prefix FROM ps_plus_catalog_categories ORDER BY tier"
CHECK_CONSTRAINTS_SQL: Final = """
    SELECT pg_get_constraintdef(c.oid) FROM pg_constraint c JOIN pg_class t ON t.oid = c.conrelid WHERE
    t.relname = %s AND c.contype = 'c' AND pg_get_constraintdef(c.oid) LIKE %s
"""
COLUMNS_NAMED_LIKE_SQL: Final = """
    SELECT table_name, column_name FROM information_schema.columns WHERE table_schema = 'public' AND
    (column_name ILIKE %s OR column_name ILIKE %s)
"""
CONCEPT_GAME_SQL: Final = "SELECT game_id FROM game_concepts WHERE concept_id = %s"
COUNT_ACTIONS_SQL: Final = "SELECT count(*) FROM account_action_log WHERE identity_sub = %s"
COUNT_COLLECTION_FOLLOWS_SQL: Final = "SELECT count(*) FROM collection_follows WHERE definition_id = %s"
COUNT_CONCEPT_GAMES_SQL: Final = "SELECT count(*) FROM game_concepts WHERE concept_id = %s"
COUNT_CONSOLE_INSTALLS_SQL: Final = "SELECT count(*) FROM console_installs WHERE console_id = %s"
COUNT_DEFINITION_ITEMS_SQL: Final = "SELECT count(*) FROM collection_definition_items WHERE definition_id = %s"
COUNT_DEVICE_INSTALLS_SQL: Final = "SELECT count(*) FROM storage_device_installs WHERE device_id = %s"
COUNT_FOLLOWS_SQL: Final = "SELECT count(*) FROM follows WHERE follower_sub = %s AND followed_sub = %s"
COUNT_FRANCHISE_RULES_SQL: Final = "SELECT count(*) FROM franchise_rules"
COUNT_GAMES_SQL: Final = "SELECT count(*) FROM games"
COUNT_GAMES_TITLED_LIKE_SQL: Final = "SELECT count(*) FROM games WHERE normalized_title LIKE %s"
COUNT_GAME_SQL: Final = "SELECT count(*) FROM games WHERE game_id = %s"
COUNT_GENRES_SQL: Final = "SELECT count(*) FROM genres"
COUNT_NAME_OVERRIDES_SQL: Final = "SELECT count(*) FROM game_name_overrides WHERE concept_id = %s"
COUNT_OWNED_ROWS_SQL: Final = "SELECT count(*) FROM {table} WHERE identity_sub = %s"
COUNT_PROFILES_SQL: Final = "SELECT count(*) FROM user_profiles WHERE identity_sub = %s"
COUNT_PUBLISHER_TIERS_SQL: Final = "SELECT count(*) FROM publisher_tiers"
COUNT_RUN_ITEMS_SQL: Final = "SELECT count(*) FROM collection_items WHERE run_id = %s"
COUNT_SNAPSHOTS_SQL: Final = "SELECT count(*) FROM entitlement_snapshots WHERE pull_id = %s"
DEAD_COLUMNS_SQL: Final = """
    SELECT table_name, column_name FROM information_schema.columns WHERE table_schema = 'public' AND
    ((table_name = 'collection_items' AND column_name IN ('collection_status', 'rotation_tier')) OR (table_name
    = 'game_enrichment' AND column_name IN ('manual_score_override', 'is_free_to_play')))
"""
DELETE_CONSOLE_SQL: Final = "DELETE FROM user_consoles WHERE console_id = %s"
DEVICE_CONSOLE_SQL: Final = "SELECT console_id FROM storage_devices WHERE device_id = %s"
DEVICE_INSTALL_SQL: Final = "SELECT installed FROM storage_device_installs WHERE device_id = %s AND game_id = %s"
EDITION_RANKS_SQL: Final = "SELECT keyword, rank FROM edition_ranks ORDER BY rank, keyword"
ENTRY_ACTIVITY_SQL: Final = "SELECT identity_sub, is_active FROM library_entries WHERE game_id = %s ORDER BY is_active"
ENTRY_PLATFORMS_SQL: Final = "SELECT platform FROM library_entry_platforms WHERE identity_sub = %s AND game_id = %s"
ENTRY_SOURCE_SQL: Final = "SELECT source, owned_edition FROM library_entries WHERE identity_sub = %s AND game_id = %s"
EXPLAIN_TITLE_SEARCH_SQL: Final = "EXPLAIN SELECT game_id FROM games WHERE canonical_title ILIKE %s"
EXTRA_CATEGORY_SQL: Final = "SELECT category_id FROM ps_plus_catalog_categories WHERE tier = 'extra'"
FILTER_PREDICATE_SQL: Final = "SELECT filter_predicate FROM collection_definitions WHERE identity_sub = %s"
FRANCHISE_OF_PATTERN_SQL: Final = "SELECT franchise FROM franchise_rules WHERE pattern = %s"
INDEX_DEFINITION_SQL: Final = "SELECT indexdef FROM pg_indexes WHERE indexname = %s"
INSERT_ACTION_SQL: Final = "INSERT INTO account_action_log (identity_sub, action) VALUES (%s, %s)"
INSERT_ATTEMPTED_ENRICHMENT_SQL: Final = """
    INSERT INTO game_enrichment (game_id, rawg_enriched, opencritic_enriched, rawg_attempted_at) VALUES (%s, %s,
    %s, %s)
"""
INSERT_BARE_CATALOG_ROW_SQL: Final = "INSERT INTO psn_catalog_cache (title_id) VALUES (%s)"
INSERT_CANDIDATE_ENTRY_SQL: Final = """
    INSERT INTO library_entries (identity_sub, game_id, is_active, winning_entitlement_id,
    trophy_percent_completed) VALUES (%s, %s, %s, %s, %s)
"""
INSERT_CODED_JOB_RUN_SQL: Final = "INSERT INTO job_runs (run_id, kind, status, error_code) VALUES (%s, %s, %s, %s)"
INSERT_COLLECTION_FOLLOW_SQL: Final = "INSERT INTO collection_follows (follower_sub, definition_id) VALUES (%s, %s)"
INSERT_COLLECTION_RUN_SQL: Final = """
    INSERT INTO collection_runs (run_id, identity_sub, definition_id, spec_snapshot) VALUES (%s, %s, %s, %s)
"""
INSERT_CONCEPT_LINK_SQL: Final = "INSERT INTO game_concepts (concept_id, game_id, product_id) VALUES (%s, %s, %s)"
INSERT_CONSOLE_INSTALL_SQL: Final = "INSERT INTO console_installs (console_id, game_id) VALUES (%s, %s)"
INSERT_CONSOLE_SQL: Final = """
    INSERT INTO user_consoles (console_id, identity_sub, name, platform, raw_capacity_gb) VALUES (%s, %s, %s,
    %s, %s)
"""
INSERT_DEFINITION_ITEM_SQL: Final = """
    INSERT INTO collection_definition_items (definition_id, game_id, rank) VALUES (%s, %s, %s)
"""
INSERT_DEFINITION_SQL: Final = """
    INSERT INTO collection_definitions (definition_id, identity_sub, name, kind) VALUES (%s, %s, %s, %s)
"""
INSERT_DEVICE_INSTALL_SQL: Final = "INSERT INTO storage_device_installs (device_id, game_id) VALUES (%s, %s)"
INSERT_DOWNLOAD_SIZE_SQL: Final = """
    INSERT INTO game_download_sizes (game_id, platform, bytes, fetched_at) VALUES (%s, %s, %s, now())
"""
INSERT_ENRICHMENT_KEY_SQL: Final = """
    INSERT INTO user_enrichment_keys (identity_sub, rawg_api_key_enc, rawg_added_at) VALUES (%s, %s, now())
"""
INSERT_ENTRY_PLATFORM_SQL: Final = """
    INSERT INTO library_entry_platforms (identity_sub, game_id, platform) VALUES (%s, %s, %s)
"""
INSERT_ENTRY_SQL: Final = """
    INSERT INTO library_entries (identity_sub, game_id, winning_entitlement_id) VALUES (%s, %s, %s)
"""
INSERT_EXCLUSION_SQL: Final = "INSERT INTO library_exclusions (identity_sub, game_id, reason) VALUES (%s, %s, %s)"
INSERT_FILTERED_DEFINITION_SQL: Final = """
    INSERT INTO collection_definitions (identity_sub, name, kind, filter_predicate) VALUES (%s, %s, %s, %s)
"""
INSERT_FOLLOW_SQL: Final = "INSERT INTO follows (follower_sub, followed_sub) VALUES (%s, %s)"
INSERT_GAME_OF_KIND_SQL: Final = """
    INSERT INTO games (canonical_title, normalized_title, content_kind) VALUES (%s, %s, %s)
"""
INSERT_GAME_SQL: Final = "INSERT INTO games (game_id, canonical_title, normalized_title) VALUES (%s, %s, %s)"
INSERT_GENRE_LINK_SQL: Final = "INSERT INTO game_enrichment (game_id, genre_id) VALUES (%s, %s)"
INSERT_INACTIVE_ENTRY_SQL: Final = """
    INSERT INTO library_entries (identity_sub, game_id, is_active, winning_entitlement_id) VALUES (%s, %s,
    false, 'ent-a')
"""
INSERT_INACTIVE_SNAPSHOT_SQL: Final = """
    INSERT INTO entitlement_snapshots (identity_sub, pull_id, entitlement_id, title_id, active, raw,
    first_seen_at, last_seen_at) VALUES (%s, %s, %s, %s, false, %s, now(), now())
"""
INSERT_INSTALLED_GAME_SQL: Final = "INSERT INTO console_installs (console_id, game_id, installed) VALUES (%s, %s, true)"
INSERT_JOB_RUN_SQL: Final = "INSERT INTO job_runs (run_id, kind, status) VALUES (%s, %s, %s)"
INSERT_KIND_GAME_SQL: Final = """
    INSERT INTO games (game_id, canonical_title, normalized_title, content_kind) VALUES (%s, %s, %s, %s)
"""
INSERT_MEASURED_SIZE_SQL: Final = """
    INSERT INTO game_measured_sizes (game_id, platform, size_gb, recorded_by) VALUES (%s, %s, %s, %s)
"""
INSERT_MEMBERSHIP_SQL: Final = """
    INSERT INTO ps_plus_catalog_memberships (title_id, category_id, store_product_id, first_seen_walk_id,
    last_seen_walk_id, first_seen_at, last_seen_at, left_at, raw) VALUES (%s, %s, %s, %s, %s, %s, %s, %s, %s)
"""
INSERT_NAME_OVERRIDE_WITHOUT_PRODUCT_SQL: Final = """
    INSERT INTO game_name_overrides (concept_id, override_name, reason) VALUES (%s, %s, %s)
"""
INSERT_PRODUCT_NAME_OVERRIDE_SQL: Final = """
    INSERT INTO game_name_overrides (concept_id, product_id, override_name, reason)
    VALUES (%s, %s, %s, %s)
"""
INSERT_PROFILE_SQL: Final = "INSERT INTO user_profiles (identity_sub, is_public) VALUES (%s, %s)"
INSERT_PULL_SQL: Final = """
    INSERT INTO entitlement_pulls (pull_id, identity_sub, source, entry_count) VALUES (%s, %s, %s, %s)
"""
INSERT_RAWG_MISS_SQL: Final = "INSERT INTO rawg_cache (normalized_title, rawg_game_id, raw) VALUES (%s, NULL, NULL)"
INSERT_RAWG_ROW_SQL: Final = "INSERT INTO rawg_cache (normalized_title, rawg_game_id, raw) VALUES (%s, %s, %s::jsonb)"
INSERT_RUN_ITEM_SQL: Final = "INSERT INTO collection_items (run_id, game_id, included) VALUES (%s, %s, %s)"
INSERT_SHARED_DEFINITION_SQL: Final = """
    INSERT INTO collection_definitions (definition_id, identity_sub, name, kind, visibility, share_slug) VALUES
    (%s, %s, %s, %s, %s, %s)
"""
INSERT_SLUGGED_DEFINITION_SQL: Final = """
    INSERT INTO collection_definitions (identity_sub, name, kind, share_slug) VALUES (%s, %s, %s, %s)
"""
INSERT_SNAPSHOT_SQL: Final = """
    INSERT INTO entitlement_snapshots (identity_sub, pull_id, entitlement_id, raw, first_seen_at, last_seen_at)
    VALUES (%s, %s, %s, %s, now(), now())
"""
INSERT_SOURCED_ENTRY_SQL: Final = "INSERT INTO library_entries (identity_sub, game_id, source) VALUES (%s, %s, %s)"
INSERT_STORAGE_DEVICE_SQL: Final = """
    INSERT INTO storage_devices (device_id, identity_sub, console_id, name, kind, capacity_gb) VALUES (%s, %s,
    %s, %s, %s, %s)
"""
INSERT_TARGETED_DEFINITION_SQL: Final = """
    INSERT INTO collection_definitions (identity_sub, name, kind, share_slug, install_target_console_id) VALUES
    (%s, %s, %s, %s, %s) RETURNING definition_id
"""
INSERT_TARGETED_DEFINITION_WITHOUT_ID_SQL: Final = """
    INSERT INTO collection_definitions (identity_sub, name, kind, share_slug, install_target_console_id) VALUES
    (%s, %s, %s, %s, %s)
"""
INSERT_TITLED_ENTRY_SQL: Final = """
    INSERT INTO library_entries (identity_sub, game_id, winning_entitlement_id, title_id) VALUES (%s, %s, %s,
    %s)
"""
INSERT_TWO_INSTALLED_DEVICE_GAMES_SQL: Final = """
    INSERT INTO storage_device_installs (device_id, game_id, installed) VALUES (%s, %s, true), (%s, %s, true)
"""
INSERT_TWO_SNAPSHOTS_SQL: Final = """
    INSERT INTO entitlement_snapshots (identity_sub, pull_id, entitlement_id, raw, first_seen_at, last_seen_at)
    VALUES (%s, %s, %s, %s, now(), now()), (%s, %s, %s, %s, now(), now())
"""
INSERT_TWO_STORAGE_DEVICES_SQL: Final = """
    INSERT INTO storage_devices (device_id, identity_sub, console_id, name, kind, capacity_gb) VALUES (%s, %s,
    %s, %s, %s, %s), (%s, %s, %s, %s, %s, %s)
"""
INSERT_TWO_TITLED_SNAPSHOTS_SQL: Final = """
    INSERT INTO entitlement_snapshots (identity_sub, pull_id, entitlement_id, title_id, raw, first_seen_at,
    last_seen_at) VALUES (%s, %s, %s, %s, %s, now(), now()), (%s, %s, %s, %s, %s, now(), now())
"""
INSERT_TWO_USERS_SQL: Final = "INSERT INTO app_users (identity_sub) VALUES (%s), (%s)"
INSERT_UNINSTALLED_DEVICE_GAME_SQL: Final = """
    INSERT INTO storage_device_installs (device_id, game_id, installed) VALUES (%s, %s, false)
"""
INSERT_UNNUMBERED_CONSOLE_SQL: Final = """
    INSERT INTO user_consoles (identity_sub, name, platform, raw_capacity_gb) VALUES (%s, %s, %s, %s)
"""
INSERT_UNSHARED_DEFINITION_SQL: Final = """
    INSERT INTO collection_definitions (identity_sub, name, kind) VALUES (%s, %s, %s)
"""
INSERT_UNTARGETED_DEFINITION_SQL: Final = """
    INSERT INTO collection_definitions (identity_sub, name, kind, share_slug) VALUES (%s, %s, %s, %s) RETURNING
    definition_id
"""
INSERT_USER_JOB_RUN_SQL: Final = "INSERT INTO job_runs (run_id, kind, identity_sub) VALUES (%s, %s, %s)"
INSERT_USER_SQL: Final = "INSERT INTO app_users (identity_sub) VALUES (%s)"
INSERT_VISIBLE_DEFINITION_SQL: Final = """
    INSERT INTO collection_definitions (identity_sub, name, kind, visibility) VALUES (%s, %s, %s, %s)
"""
INSERT_WALKED_TITLE_SQL: Final = """
    INSERT INTO psn_catalog_cache (title_id, game_id, store_product_id) VALUES (%s, %s, %s)
"""
INSERT_WALK_SQL: Final = """
    INSERT INTO ps_plus_catalog_walks (walk_id, category_id, started_at, completed_at, reported_total) VALUES
    (%s, %s, %s, %s, %s)
"""
INSTALL_TARGET_SQL: Final = "SELECT install_target_console_id FROM collection_definitions WHERE definition_id = %s"
JOB_RUN_ERROR_CODE_SQL: Final = "SELECT error_code FROM job_runs WHERE run_id = %s"
JOB_RUN_STATUS_SQL: Final = "SELECT status FROM job_runs WHERE run_id = %s"
KEY_REJECTIONS_SQL: Final = """
    SELECT rawg_key_rejected_at, opencritic_key_rejected_at FROM user_enrichment_keys WHERE identity_sub = %s
"""
LEGACY_PLATFORM_COLUMNS_SQL: Final = """
    SELECT column_name FROM information_schema.columns WHERE table_schema = 'public' AND table_name =
    'library_entries' AND column_name IN ('native_ps5', 'ps4_eligible')
"""
MATCHED_ENTRY_SQL: Final = """
    SELECT np_communication_id, trophy_match_method, trophy_percent_completed, trophy_progress_fetched_at IS NOT
    NULL FROM library_entries WHERE identity_sub = %s AND game_id = %s
"""
MEASURED_BY_SQL: Final = "SELECT recorded_by FROM game_measured_sizes WHERE game_id = %s AND platform = %s"
MEASURED_SIZE_SQL: Final = "SELECT size_gb, recorded_by FROM game_measured_sizes WHERE game_id = %s AND platform = %s"
MEASURED_SIZE_TOTALS_SQL: Final = """
    SELECT count(*), max(size_gb) FROM game_measured_sizes WHERE game_id = %s AND platform = %s
"""
MEDIA_CEILINGS_SQL: Final = """
    SELECT platform_id, media_ceiling_gb FROM platforms WHERE media_ceiling_gb IS NOT NULL ORDER BY 1
"""
NORMALIZED_TITLE_SQL: Final = "SELECT normalized_title FROM games WHERE game_id = %s"
PUBLIC_TABLES_SQL: Final = "SELECT table_name FROM information_schema.tables WHERE table_schema = 'public'"
RAWG_FETCHED_AT_SQL: Final = "SELECT fetched_at FROM rawg_cache WHERE normalized_title = %s"
RAWG_ROWS_UNDER_THREE_KEYS_SQL: Final = """
    SELECT normalized_title, rawg_game_id, raw FROM rawg_cache WHERE normalized_title IN (%s, %s, %s)
"""
RAWG_ROWS_UNDER_TWO_KEYS_SQL: Final = """
    SELECT normalized_title, rawg_game_id, raw FROM rawg_cache WHERE normalized_title IN (%s, %s)
"""
RAWG_ROW_AGE_SQL: Final = """
    SELECT normalized_title, rawg_game_id, fetched_at FROM rawg_cache WHERE normalized_title = %s
"""
RAWG_ROW_SQL: Final = """
    SELECT normalized_title, rawg_game_id, raw, fetched_at FROM rawg_cache WHERE normalized_title = %s
"""
REJECT_RAWG_KEY_SQL: Final = "UPDATE user_enrichment_keys SET rawg_key_rejected_at = now() WHERE identity_sub = %s"
REWARD_MEMBERSHIP_TYPES_SQL: Final = """
    SELECT entitlement_id, reward_membership_type FROM entitlement_snapshots WHERE identity_sub = %s ORDER BY
    entitlement_id
"""
SET_TROPHY_MATCH_SQL: Final = """
    UPDATE library_entries SET np_communication_id = %s, trophy_match_method = %s, trophy_match_attempted_at =
    now(), trophy_percent_completed = %s, trophy_progress_fetched_at = CASE WHEN %s::smallint IS NULL THEN
    trophy_progress_fetched_at ELSE now() END WHERE identity_sub = %s AND game_id = %s
"""
TABLES_NAMED_SQL: Final = """
    SELECT table_name FROM information_schema.tables WHERE table_schema = 'public' AND table_name = ANY(%s)
"""
TWO_COLUMNS_SQL: Final = """
    SELECT table_name, column_name FROM information_schema.columns WHERE table_schema = 'public' AND
    ((table_name = %s AND column_name = %s) OR (table_name = %s AND column_name = %s))
"""
UNATTEMPTED_ENRICHMENTS_SQL: Final = """
    SELECT game_id FROM game_enrichment WHERE rawg_attempted_at IS NULL AND game_id IN (%s, %s, %s)
"""
UNMATCHED_ENTRY_SQL: Final = """
    SELECT np_communication_id, trophy_percent_completed, trophy_progress_fetched_at, trophy_match_attempted_at
    IS NOT NULL FROM library_entries WHERE identity_sub = %s AND game_id = %s
"""
