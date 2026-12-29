from __future__ import annotations

from typing import Final

SDK_METRIC_EXPORT_INTERVAL_MILLIS: Final = 60_000
GRPC_EXPORT_TIMEOUT_SECONDS: Final = 10
ONE_ARGUMENT_FORMAT: Final = "%s"
TRACE_PARENT_PATTERN: Final = r"^00-[0-9a-f]{32}-[0-9a-f]{16}-[0-9a-f]{2}$"

SOCKET_KEEPALIVE_OPTION: Final = "socket_keepalive"
HEALTH_CHECK_INTERVAL_OPTION: Final = "health_check_interval"
RETRY_OPTION: Final = "retry"
RETRY_ON_ERROR_OPTION: Final = "retry_on_error"

RATE_LIMITED_STATUS: Final = "rate_limited"
PLAY_DURATION_FORMAT: Final = "PT{hours}H{minutes}M{seconds}S"

SMALLEST_FIRST_PAGE_PSN_HAS_RETURNED: Final = 15
UPSELL_TEXT_KEY: Final = "upsellText"
REGION_FIELD: Final = "region"
TITLE_FIELDS_A_CLIENT_MIGHT_CLAIM: Final = ("name", "canonical_title")

PLAIN_HTTP_SCHEME: Final = "http"

FUNCTIONS_WORKER_TITLE_LOCK_CLASS: Final = 1
FLEET_LEVEL_NAMES: Final = {
    "DEBUG": "Debug",
    "INFO": "Information",
    "WARNING": "Warning",
    "ERROR": "Error",
    "CRITICAL": "Fatal",
}

RULED_HIGH_COMPOSITE_THRESHOLD: Final = 85.0
RULED_MID_COMPOSITE_THRESHOLD: Final = 75.0
RULED_HIGH_COMPOSITE_POINTS: Final = 3
RULED_MID_COMPOSITE_POINTS: Final = 1
RULED_FRANCHISE_POINTS: Final = 1
RULED_F2P_PENALTY_POINTS: Final = 3

FIRST_SETTING_POSITION: Final = 0
SECOND_SETTING_POSITION: Final = 1
NO_DELAY_SECONDS: Final = 0
