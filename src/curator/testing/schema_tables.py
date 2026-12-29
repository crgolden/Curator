from __future__ import annotations

from typing import Final

from curator.catalog.ps_plus_repository import PS_PLUS_REWARD_MEMBERSHIP_TYPE, PsPlusTier
from curator.psn.title_platform import ConsolePlatform

EXPECTED_TABLES: Final = {
    "app_users",
    "psn_links",
    "psn_test_accounts",
    "entitlement_pulls",
    "entitlement_snapshots",
    "games",
    "game_concepts",
    "game_name_overrides",
    "genres",
    "game_enrichment",
    "rawg_cache",
    "opencritic_cache",
    "psn_catalog_cache",
    "global_exclusions",
    "franchise_rules",
    "edition_ranks",
    "publisher_tiers",
    "size_estimates",
    "library_entries",
    "library_exclusions",
    "user_consoles",
    "game_measured_sizes",
    "collection_definitions",
    "collection_definition_items",
    "collection_runs",
    "collection_items",
    "console_installs",
    "job_runs",
    "user_enrichment_keys",
    "opencritic_pagination_cursor",
    "account_action_log",
    "user_profiles",
    "follows",
    "ps_plus_catalog_categories",
    "ps_plus_catalog_walks",
    "ps_plus_catalog_memberships",
    "game_download_sizes",
}
USER_OWNED_TABLES: Final = (
    "entitlement_pulls",
    "library_entries",
    "library_exclusions",
    "user_consoles",
    "storage_devices",
    "collection_definitions",
    "collection_runs",
    "job_runs",
)
RETIRED_SEARCH_CACHE_TABLES: Final = ("psn_game_search_cache", "psn_player_search_cache")
RETIRED_RULE_TABLES: Final = ("exclusion_rules", "data_quality_flags", "data_quality_flag_games")
NEVER_POPULATED_COLUMNS: Final = ("games", "search_names", "game_enrichment", "collection_tier")
PRICE_AND_CONCEPT_COLUMNS: Final = {
    "price_is_free",
    "price_tied_to_subscription",
    "price_base_cents",
    "price_discounted_cents",
    "price_discount_text",
    "price_fetched_at",
    "concept_type",
}
PERSONAL_DATA_COLUMN_PATTERNS: Final = ("%email%", "%npsso%")

TITLE_SEARCH_INDEX: Final = "idx_games_canonical_title_trgm"
GIN_INDEX_METHOD: Final = "USING gin"
TRIGRAM_OPERATOR_CLASS: Final = "gin_trgm_ops"

TIER_COLUMN: Final = ("ps_plus_catalog_categories", "tier")
STOPPED_REASON_COLUMN: Final = ("ps_plus_catalog_walks", "stopped_reason")
CLOSED_SET_DEFINITION: Final = "CHECK (({column} = ANY%"
CLOSED_SET_MEMBER: Final = r"'([^']*)'::text"

SEEDED_MEDIA_CEILINGS_GB: Final = [
    (ConsolePlatform.PS3, 50.0),
    (ConsolePlatform.PSP, 1.8),
    (ConsolePlatform.PSVITA, 4.0),
]
SEEDED_BASE_EDITION_RANK: Final = ("standard edition", 0)
SEEDED_REPORTING_NAME_PREFIXES: Final = [
    (PsPlusTier.EXTRA, "SPAR_GMA_PSGC"),
    (PsPlusTier.PREMIUM, "SPAR_GMA_PSPLUS_CC"),
]
SEEDED_FRANCHISE_PATTERN: Final = "call of duty"
SEEDED_FRANCHISE: Final = "Call of Duty"

PSN_CREDENTIAL_REJECTED: Final = "psn_credential_rejected"
RUN_ABANDONED: Final = "abandoned"
LIVE_PULL_SOURCE: Final = "curator-live"
MANUAL_SOURCE: Final = "manual"
FUZZY_MATCH: Final = "fuzzy"
PS_PLUS_REWARD_PAYLOAD: Final = {"rewardMeta": {"rewardMembershipType": PS_PLUS_REWARD_MEMBERSHIP_TYPE}}
RAWG_SLUG_KEY: Final = "slug"

TYPOGRAPHIC_APOSTROPHE: Final = "\u2019"
SECOND_TYPOGRAPHIC_APOSTROPHE: Final = "\u2018"
ASCII_APOSTROPHE: Final = "'"
