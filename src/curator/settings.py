from __future__ import annotations

from dataclasses import dataclass
from typing import Final
from urllib.parse import urlparse

from curator.persistence.config import ConfigError, DotenvFile, resolve_setting
from curator.persistence.connection import resolve_database_url
from curator.persistence.crypto import TOKEN_KEY_ENV

OIDC_AUTHORITY: Final = "OIDC_AUTHORITY"

APP_SERVICE_SITE_NAME: Final = "WEBSITE_SITE_NAME"
ALLOY_ENDPOINT: Final = "AlloyEndpoint"
ELASTICSEARCH_NODE: Final = "ElasticsearchNode"
ELASTICSEARCH_USERNAME: Final = "ElasticsearchUsername"
ELASTICSEARCH_PASSWORD: Final = "ElasticsearchPassword"
LOG_LEVEL_ENV_NAMES: Final = ("LogLevel", "Logging__LogLevel__Default")
DEFAULT_LOG_LEVEL: Final = "WARNING"

STORE_QUERY_HASH: Final = "StoreQueryHash"
STORE_GRAPHQL_ENDPOINT: Final = "StoreGraphqlEndpoint"

SERVICE_BUS_NAMESPACE: Final = "ServiceBusNamespace"
SERVICE_BUS_CONNECTION_STRING: Final = "ServiceBusConnectionString"
REDIS_HOST: Final = "RedisHost"
REDIS_PORT: Final = "RedisPort"
REDIS_PASSWORD: Final = "RedisPassword"
REDIS_SSL: Final = "RedisSsl"

TRUE_SPELLING: Final = "true"
FALSE_SPELLING: Final = "false"
BOOLEAN_SPELLINGS: Final = {TRUE_SPELLING: True, FALSE_SPELLING: False}

MISSING_SETTING_MESSAGE: Final = "No {key} found. Set {key} as an environment variable or in a .env file."
RELATIVE_URL_MESSAGE: Final = "{key} must be an absolute URL."
NOT_AN_INTEGER_MESSAGE: Final = "{key} must be an integer."
NOT_A_BOOLEAN_MESSAGE: Final = f"{{key}} must be {TRUE_SPELLING} or {FALSE_SPELLING}."
MISSING_STORE_QUERY_HASH_MESSAGE: Final = (
    f"No {STORE_QUERY_HASH} found. Set {STORE_QUERY_HASH}__0 (then __1, ... in the order to try them) "
    "as an environment variable or in a .env file."
)
MISSING_SERVICE_BUS_MESSAGE: Final = (
    f"No Service Bus configured. Set {SERVICE_BUS_NAMESPACE} (or {SERVICE_BUS_CONNECTION_STRING} "
    "locally) as an environment variable or in a .env file."
)


@dataclass(frozen=True)
class Settings:
    oidc_authority: str
    token_key: str
    database_url: str
    store_graphql_endpoint: str
    store_query_hashes: tuple[str, ...]
    alloy_endpoint: str | None = None
    elasticsearch_node: str | None = None
    elasticsearch_username: str | None = None
    elasticsearch_password: str | None = None
    log_level: str = DEFAULT_LOG_LEVEL
    service_bus_namespace: str | None = None
    service_bus_connection_string: str | None = None
    redis_host: str | None = None
    redis_port: int | None = None
    redis_password: str | None = None
    redis_ssl: bool | None = None

    @classmethod
    def from_config(cls, dotenv_file: DotenvFile | None = None) -> Settings:
        oidc_authority = _require(OIDC_AUTHORITY, dotenv_file)
        token_key = _require(TOKEN_KEY_ENV, dotenv_file)
        database_url = resolve_database_url(dotenv_file=dotenv_file)
        store_graphql_endpoint = _require_url(STORE_GRAPHQL_ENDPOINT, dotenv_file)
        store_query_hashes = _resolve_indexed(STORE_QUERY_HASH, dotenv_file)
        if not store_query_hashes:
            raise ConfigError(MISSING_STORE_QUERY_HASH_MESSAGE, STORE_QUERY_HASH)

        telemetry_url = _require_url if _optional(APP_SERVICE_SITE_NAME, dotenv_file) else _optional_url
        alloy_endpoint = telemetry_url(ALLOY_ENDPOINT, dotenv_file)
        elasticsearch_node = telemetry_url(ELASTICSEARCH_NODE, dotenv_file)
        elasticsearch_username: str | None = None
        elasticsearch_password: str | None = None
        if elasticsearch_node is not None:
            elasticsearch_username = _require(ELASTICSEARCH_USERNAME, dotenv_file)
            elasticsearch_password = _require(ELASTICSEARCH_PASSWORD, dotenv_file)
        log_level = resolve_setting(None, env_names=LOG_LEVEL_ENV_NAMES, dotenv_file=dotenv_file)
        service_bus_namespace = _optional(SERVICE_BUS_NAMESPACE, dotenv_file)
        service_bus_connection_string = _optional(SERVICE_BUS_CONNECTION_STRING, dotenv_file)
        if not service_bus_namespace and not service_bus_connection_string:
            raise ConfigError(MISSING_SERVICE_BUS_MESSAGE, SERVICE_BUS_NAMESPACE)

        return cls(
            oidc_authority=oidc_authority,
            token_key=token_key,
            database_url=database_url,
            store_graphql_endpoint=store_graphql_endpoint,
            store_query_hashes=store_query_hashes,
            alloy_endpoint=alloy_endpoint,
            elasticsearch_node=elasticsearch_node,
            elasticsearch_username=elasticsearch_username,
            elasticsearch_password=elasticsearch_password,
            log_level=(log_level or DEFAULT_LOG_LEVEL).upper(),
            service_bus_namespace=service_bus_namespace,
            service_bus_connection_string=service_bus_connection_string,
            redis_host=_require(REDIS_HOST, dotenv_file),
            redis_port=_require_int(REDIS_PORT, dotenv_file),
            redis_password=_optional(REDIS_PASSWORD, dotenv_file),
            redis_ssl=_require_bool(REDIS_SSL, dotenv_file),
        )


def indexed_setting(prefix: str, index: int) -> str:
    return f"{prefix}__{index}"


def _resolve_indexed(prefix: str, dotenv_file: DotenvFile | None) -> tuple[str, ...]:
    values: list[str] = []
    while (value := _optional(indexed_setting(prefix, len(values)), dotenv_file)) is not None:
        values.append(value)
    return tuple(values)


def _optional(key: str, dotenv_file: DotenvFile | None) -> str | None:
    return resolve_setting(None, env_names=(key,), dotenv_file=dotenv_file)


def _require(key: str, dotenv_file: DotenvFile | None) -> str:
    value = _optional(key, dotenv_file)
    if value:
        return value
    raise ConfigError(MISSING_SETTING_MESSAGE.format(key=key), key)


def _require_url(key: str, dotenv_file: DotenvFile | None) -> str:
    raw = _require(key, dotenv_file)
    parsed = urlparse(raw)
    if not parsed.scheme or not parsed.netloc:
        raise ConfigError(RELATIVE_URL_MESSAGE.format(key=key), key)
    return raw


def _optional_url(key: str, dotenv_file: DotenvFile | None) -> str | None:
    return _require_url(key, dotenv_file) if _optional(key, dotenv_file) else None


def _require_int(key: str, dotenv_file: DotenvFile | None) -> int:
    raw = _require(key, dotenv_file)
    try:
        return int(raw)
    except ValueError as exc:
        raise ConfigError(NOT_AN_INTEGER_MESSAGE.format(key=key), key) from exc


def _require_bool(key: str, dotenv_file: DotenvFile | None) -> bool:
    spelling = _require(key, dotenv_file).strip().lower()
    if spelling not in BOOLEAN_SPELLINGS:
        raise ConfigError(NOT_A_BOOLEAN_MESSAGE.format(key=key), key)
    return BOOLEAN_SPELLINGS[spelling]
