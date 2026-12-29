from __future__ import annotations

import random
import string
import uuid
from datetime import UTC, datetime, timedelta
from ipaddress import IPV4LENGTH, IPV6LENGTH, IPv4Address, IPv6Address
from typing import Final

from curator.catalog.content_kind import CONTENT_KINDS, ContentKind
from curator.catalog.ps_plus_repository import PsPlusTier

RANDOM: Final = random.SystemRandom()

TOKEN_LENGTH: Final = 8
SHORT_TOKEN_LENGTH: Final = 6
TOP_LEVEL_DOMAIN_LENGTH: Final = 3
SHARE_SLUG_LENGTH: Final = 12
DEVICE_ID_LENGTH: Final = 16
PRODUCT_LABEL_LENGTH: Final = 16
NPSSO_LENGTH: Final = 64
SHORTEST_HANDLE: Final = 3
LONGEST_HANDLE: Final = 16
LONGEST_FRAGMENT: Final = 3
LONGEST_BLANK: Final = 3
BLANK_CHARACTERS: Final = " \t"
HALF_ALPHABET: Final = 13
LOWER_FIRST_HALF: Final = string.ascii_lowercase[:HALF_ALPHABET]
LOWER_SECOND_HALF: Final = string.ascii_lowercase[HALF_ALPHABET:]
ALPHANUMERIC: Final = string.ascii_letters + string.digits
BASE64_PUNCTUATION: Final = "+/-_="
PUNCTUATION_OUTSIDE_BASE64: Final = sorted(set(string.punctuation) - set(BASE64_PUNCTUATION))
LETTERS_BY_ACCENTED_FORM: Final = {"ö": "o", "é": "e", "ñ": "n"}

LARGEST_TITLE_NUMBER: Final = 99_999
PS3_TITLE_ID: Final = "BLUS{:05d}_00"
PS4_TITLE_ID: Final = "CUSA{:05d}_00"
PS5_TITLE_ID: Final = "PPSA{:05d}_00"
PS_PLUS_SKU_TITLE_ID: Final = "NPIA{:05d}_01"
UNMAPPED_TITLE_ID: Final = "{}{:05d}_00"
NP_COMMUNICATION_ID: Final = "NPWR{:05d}_00"
SMALLEST_UNMAPPED_PREFIX: Final = 1_000
LARGEST_UNMAPPED_PREFIX: Final = 9_999
STORE_PRODUCT_ID: Final = "UP{:04d}-{}-{}"
LARGEST_PUBLISHER_NUMBER: Final = 9_999
SMALLEST_CONCEPT_ID: Final = 10_000_000
LARGEST_CONCEPT_ID: Final = 99_999_999
SMALLEST_ACCOUNT_ID: Final = 10**15
LARGEST_ACCOUNT_ID: Final = 10**19
TROPHY_GROUP_ID: Final = "{:03d}"
LARGEST_TROPHY_GROUP: Final = 999
GROUP_ID: Final = "{}{}-{}"
GROUP_ID_TAIL_LENGTH: Final = 8
LARGEST_GROUP_COUNTER: Final = 999_999
DIRECT_MESSAGE_GROUP_ID: Final = "~{}.{}"
DIRECT_MESSAGE_HALF_LENGTH: Final = 16
LARGEST_RAWG_GAME_ID: Final = 999_999

COVER_IMAGE_URL: Final = "https://image.api.playstation.com/{}.png"
SECURE_URL: Final = "https://{}/{}"
ENDPOINT_URL: Final = "https://{}.{}"
ENDPOINT_DOMAIN_LENGTH: Final = 4
DATABASE_URL: Final = "postgresql://{}/{}"
DATABASE_URL_WITH_CREDENTIALS: Final = "postgresql://{user}:{password}@{host}:{port}/{dbname}"
NON_VERIFYING_SSL_MODES: Final = ("disable", "allow", "prefer", "require")
EMAIL_ADDRESS: Final = "{}@{}.{}"
SERVICE_BUS_NAMESPACE: Final = "{}.servicebus.windows.net"
SERVICE_BUS_CONNECTION_STRING: Final = "Endpoint=sb://{}/;SharedAccessKeyName={};SharedAccessKey={}"
ENV_VAR_NAME: Final = "CURATOR_TEST_{}"
SMALLEST_UNPRIVILEGED_PORT: Final = 1_024
LARGEST_PORT: Final = 65_535

CLOCK_TOLERANCE: Final = timedelta(seconds=10)
SHORTEST_AGE_SECONDS: Final = 60
LONGEST_AGE_SECONDS: Final = 10**7
SHORTEST_INTERVAL_SECONDS: Final = 60
LONGEST_INTERVAL_SECONDS: Final = 600
SHORTEST_ACCESS_LIFETIME_SECONDS: Final = 600
LONGEST_ACCESS_LIFETIME_SECONDS: Final = 7_200
SHORTEST_REFRESH_LIFETIME_SECONDS: Final = 86_400
LONGEST_REFRESH_LIFETIME_SECONDS: Final = 5_184_000

LARGEST_PRICE_CENTS: Final = 9_999
SMALLEST_THOUSANDS_PRICE_CENTS: Final = 100_000
LARGEST_THOUSANDS_PRICE_CENTS: Final = 99_999_999
LARGEST_COUNT: Final = 500
LARGEST_SMALL_COUNT: Final = 9
WHOLE_PERCENT: Final = 100
HIGHEST_REVIEW_SCORE: Final = 100
HIGHEST_PSN_RATING: Final = 5
SCORE_DECIMALS: Final = 1
RATING_DECIMALS: Final = 2
SMALLEST_SCORE_SHARE: Final = 0.1
LARGEST_SCORE_SHARE: Final = 0.9
SIZE_DECIMALS: Final = 1
FINE_SIZE_DECIMALS: Final = 2
LARGEST_SIZE_GB: Final = 2_000
LARGEST_INSTALL_GB: Final = 100
SMALLEST_CAPACITY_GB: Final = 1_000
LARGEST_CAPACITY_GB: Final = 2_000
SMALLEST_SIZE_DIVISOR: Final = 10
LARGEST_SIZE_DIVISOR: Final = 2


def _title_number() -> int:
    return RANDOM.randint(0, LARGEST_TITLE_NUMBER)


def _direct_message_half() -> str:
    return uuid.uuid4().hex[:DIRECT_MESSAGE_HALF_LENGTH].upper()


def lowercase_token(length: int = TOKEN_LENGTH) -> str:
    return "".join(RANDOM.choices(string.ascii_lowercase, k=length))


def new_ipv4_address() -> str:
    return str(IPv4Address(RANDOM.getrandbits(IPV4LENGTH)))


def new_ipv6_address() -> str:
    return str(IPv6Address(RANDOM.getrandbits(IPV6LENGTH)))


def new_blank() -> str:
    return "".join(RANDOM.choices(BLANK_CHARACTERS, k=RANDOM.randint(1, LONGEST_BLANK)))


def new_whitespace_byte() -> int:
    return ord(RANDOM.choice(string.whitespace))


def new_punctuation_byte_outside_base64() -> int:
    return ord(RANDOM.choice(PUNCTUATION_OUTSIDE_BASE64))


def new_accented_letter_and_its_base() -> tuple[str, str]:
    return RANDOM.choice(list(LETTERS_BY_ACCENTED_FORM.items()))


def token_from_first_half_of_alphabet(length: int = TOKEN_LENGTH) -> str:
    return "".join(RANDOM.choices(LOWER_FIRST_HALF, k=length))


def token_from_second_half_of_alphabet(length: int = TOKEN_LENGTH) -> str:
    return "".join(RANDOM.choices(LOWER_SECOND_HALF, k=length))


def new_identity_sub() -> str:
    return str(uuid.uuid4())


def new_game_id() -> str:
    return str(uuid.uuid4())


def new_category_id() -> str:
    return str(uuid.uuid4())


def new_walk_id() -> str:
    return str(uuid.uuid4())


def new_definition_id() -> str:
    return str(uuid.uuid4())


def new_console_id() -> str:
    return str(uuid.uuid4())


def new_device_id() -> str:
    return lowercase_token(DEVICE_ID_LENGTH)


def new_ps4_title_id() -> str:
    return PS4_TITLE_ID.format(_title_number())


def new_ps5_title_id() -> str:
    return PS5_TITLE_ID.format(_title_number())


def new_store_product_id(title_id: str | None = None) -> str:
    return STORE_PRODUCT_ID.format(
        RANDOM.randint(0, LARGEST_PUBLISHER_NUMBER),
        title_id or new_ps4_title_id(),
        lowercase_token(PRODUCT_LABEL_LENGTH).upper(),
    )


def new_concept_id() -> str:
    return str(RANDOM.randint(SMALLEST_CONCEPT_ID, LARGEST_CONCEPT_ID))


def new_game_title() -> str:
    return f"{lowercase_token().capitalize()} {lowercase_token().capitalize()}"


def new_reporting_name(prefix: str) -> str:
    return f"{prefix}_{lowercase_token(SHORT_TOKEN_LENGTH).upper()}"


def new_online_id() -> str:
    return lowercase_token(RANDOM.randint(SHORTEST_HANDLE, LONGEST_HANDLE))


def new_account_id() -> str:
    return str(RANDOM.randint(SMALLEST_ACCOUNT_ID, LARGEST_ACCOUNT_ID))


def new_group_id() -> str:
    return GROUP_ID.format(
        uuid.uuid4().hex, uuid.uuid4().hex[:GROUP_ID_TAIL_LENGTH], RANDOM.randint(1, LARGEST_GROUP_COUNTER)
    )


def new_share_slug() -> str:
    return lowercase_token(SHARE_SLUG_LENGTH)


def new_cover_image_url() -> str:
    return COVER_IMAGE_URL.format(lowercase_token())


def new_utc_instant() -> datetime:
    return datetime.now(UTC) - timedelta(seconds=RANDOM.randint(SHORTEST_AGE_SECONDS, LONGEST_AGE_SECONDS))


def new_price_cents() -> int:
    return RANDOM.randint(1, LARGEST_PRICE_CENTS)


def new_positive_count(ceiling: int = LARGEST_COUNT) -> int:
    return RANDOM.randint(1, ceiling)


def new_percent_completed() -> int:
    return RANDOM.randint(1, WHOLE_PERCENT - 1)


def new_email_address() -> str:
    return EMAIL_ADDRESS.format(lowercase_token(), lowercase_token(), lowercase_token(TOP_LEVEL_DOMAIN_LENGTH))


def new_opaque_token() -> str:
    return uuid.uuid4().hex


def new_sha256_hash() -> str:
    return f"{uuid.uuid4().hex}{uuid.uuid4().hex}"


def new_np_communication_id() -> str:
    return NP_COMMUNICATION_ID.format(_title_number())


def new_trophy_group_id() -> str:
    return TROPHY_GROUP_ID.format(RANDOM.randint(1, LARGEST_TROPHY_GROUP))


def new_small_count() -> int:
    return RANDOM.randint(1, LARGEST_SMALL_COUNT)


def new_review_score() -> float:
    return round(RANDOM.uniform(1, HIGHEST_REVIEW_SCORE), SCORE_DECIMALS)


def new_psn_rating() -> float:
    return round(RANDOM.uniform(1, HIGHEST_PSN_RATING), RATING_DECIMALS)


def new_genre_name() -> str:
    return lowercase_token().capitalize()


def new_facet_key() -> str:
    return lowercase_token().upper()


def new_ps_plus_tier() -> PsPlusTier:
    return RANDOM.choice(tuple(PsPlusTier))


def new_non_game_kind() -> ContentKind:
    return RANDOM.choice([kind for kind in CONTENT_KINDS if kind != ContentKind.GAME])


def new_run_id() -> str:
    return str(uuid.uuid4())


def new_result_summary() -> dict[str, object]:
    return {lowercase_token(): {lowercase_token(): lowercase_token()}}


def new_flag() -> bool:
    return RANDOM.choice((True, False))


def new_size_gb() -> float:
    return round(RANDOM.uniform(1, LARGEST_SIZE_GB), SIZE_DECIMALS)


def new_storage_device_id() -> str:
    return str(uuid.uuid4())


def new_short_interval() -> timedelta:
    return timedelta(seconds=RANDOM.randint(SHORTEST_INTERVAL_SECONDS, LONGEST_INTERVAL_SECONDS))


def new_rawg_game_id() -> int:
    return RANDOM.randint(1, LARGEST_RAWG_GAME_ID)


def new_ps3_title_id() -> str:
    return PS3_TITLE_ID.format(_title_number())


def new_ps_plus_sku_title_id() -> str:
    return PS_PLUS_SKU_TITLE_ID.format(_title_number())


def new_install_size_gb() -> float:
    return round(RANDOM.uniform(1, LARGEST_INSTALL_GB), SIZE_DECIMALS)


def new_capacity_gb() -> float:
    return round(RANDOM.uniform(SMALLEST_CAPACITY_GB, LARGEST_CAPACITY_GB), SIZE_DECIMALS)


def new_size_gb_below(ceiling_gb: float) -> float:
    return round(
        RANDOM.uniform(ceiling_gb / SMALLEST_SIZE_DIVISOR, ceiling_gb / LARGEST_SIZE_DIVISOR), FINE_SIZE_DECIMALS
    )


def new_percent_above(floor: int) -> int:
    return RANDOM.randint(floor + 1, WHOLE_PERCENT)


def new_percent_below(ceiling: int) -> int:
    return RANDOM.randint(0, ceiling - 1)


def new_review_score_below(ceiling: float) -> float:
    return round(ceiling * RANDOM.uniform(SMALLEST_SCORE_SHARE, LARGEST_SCORE_SHARE), SCORE_DECIMALS)


def new_url_on_host(host: str) -> str:
    return SECURE_URL.format(host, lowercase_token())


def new_direct_message_group_id() -> str:
    return DIRECT_MESSAGE_GROUP_ID.format(_direct_message_half(), _direct_message_half())


def new_profile_handle() -> str:
    return lowercase_token(RANDOM.randint(SHORTEST_HANDLE, LONGEST_HANDLE))


def new_thousands_price_cents() -> int:
    return RANDOM.randint(SMALLEST_THOUSANDS_PRICE_CENTS, LARGEST_THOUSANDS_PRICE_CENTS)


def new_database_url() -> str:
    return DATABASE_URL.format(lowercase_token(), lowercase_token())


def new_service_bus_namespace() -> str:
    return SERVICE_BUS_NAMESPACE.format(lowercase_token())


def new_service_bus_connection_string() -> str:
    return SERVICE_BUS_CONNECTION_STRING.format(new_service_bus_namespace(), lowercase_token(), new_opaque_token())


def new_access_token_lifetime_seconds() -> int:
    return RANDOM.randint(SHORTEST_ACCESS_LIFETIME_SECONDS, LONGEST_ACCESS_LIFETIME_SECONDS)


def new_refresh_token_lifetime_seconds() -> int:
    return RANDOM.randint(SHORTEST_REFRESH_LIFETIME_SECONDS, LONGEST_REFRESH_LIFETIME_SECONDS)


def new_unmapped_title_id() -> str:
    return UNMAPPED_TITLE_ID.format(RANDOM.randint(SMALLEST_UNMAPPED_PREFIX, LARGEST_UNMAPPED_PREFIX), _title_number())


def new_title_id_fragment() -> str:
    return lowercase_token(RANDOM.randint(1, LONGEST_FRAGMENT)).upper()


def new_endpoint_url() -> str:
    return ENDPOINT_URL.format(lowercase_token(), lowercase_token(ENDPOINT_DOMAIN_LENGTH))


def new_env_var_name() -> str:
    return ENV_VAR_NAME.format(lowercase_token().upper())


def new_port() -> int:
    return RANDOM.randint(SMALLEST_UNPRIVILEGED_PORT, LARGEST_PORT)


def new_npsso() -> str:
    return "".join(RANDOM.choices(ALPHANUMERIC, k=NPSSO_LENGTH))
