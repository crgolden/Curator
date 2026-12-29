from __future__ import annotations

from dataclasses import fields

import pytest

from curator.persistence.config import ConfigError
from curator.persistence.connection import CURATOR_DATABASE_URL_ENV, DATABASE_URL_ENV
from curator.persistence.crypto import TOKEN_KEY_ENV
from curator.settings import (
    ALLOY_ENDPOINT,
    APP_SERVICE_SITE_NAME,
    ELASTICSEARCH_NODE,
    ELASTICSEARCH_PASSWORD,
    ELASTICSEARCH_USERNAME,
    FALSE_SPELLING,
    OIDC_AUTHORITY,
    REDIS_HOST,
    REDIS_PASSWORD,
    REDIS_PORT,
    REDIS_SSL,
    SERVICE_BUS_CONNECTION_STRING,
    SERVICE_BUS_NAMESPACE,
    STORE_GRAPHQL_ENDPOINT,
    STORE_QUERY_HASH,
    TRUE_SPELLING,
    Settings,
    indexed_setting,
)
from curator.testing.dotenv import MissingDotenv
from curator.testing.generated import (
    lowercase_token,
    new_database_url,
    new_endpoint_url,
    new_identity_sub,
    new_port,
    new_service_bus_namespace,
    new_sha256_hash,
)
from curator.testing.outside_values import FIRST_SETTING_POSITION, SECOND_SETTING_POSITION

_FIRST_STORE_QUERY_HASH = indexed_setting(STORE_QUERY_HASH, FIRST_SETTING_POSITION)
_SECOND_STORE_QUERY_HASH = indexed_setting(STORE_QUERY_HASH, SECOND_SETTING_POSITION)

_TELEMETRY_KEYS = (ALLOY_ENDPOINT, ELASTICSEARCH_NODE, ELASTICSEARCH_USERNAME, ELASTICSEARCH_PASSWORD)
_TELEMETRY_URL_KEYS = (ALLOY_ENDPOINT, ELASTICSEARCH_NODE)

_ANY_FIELD = fields(Settings)[0].name
_AUTHORITY = new_endpoint_url()
_TOKEN_KEY = new_identity_sub()
_DATABASE_URL = new_database_url()


def _new_url() -> str:
    return f"{new_endpoint_url()}:{new_port()}"


def _telemetry_values() -> dict[str, str | None]:
    return {
        ALLOY_ENDPOINT: _new_url(),
        ELASTICSEARCH_NODE: _new_url(),
        ELASTICSEARCH_USERNAME: new_identity_sub(),
        ELASTICSEARCH_PASSWORD: new_identity_sub(),
    }


def _set_all_required(monkeypatch, **overrides):
    values = {
        OIDC_AUTHORITY: _AUTHORITY,
        TOKEN_KEY_ENV: _TOKEN_KEY,
        CURATOR_DATABASE_URL_ENV: _DATABASE_URL,
        REDIS_HOST: lowercase_token(),
        REDIS_PORT: str(new_port()),
        REDIS_SSL: FALSE_SPELLING,
        SERVICE_BUS_NAMESPACE: new_service_bus_namespace(),
        STORE_GRAPHQL_ENDPOINT: _new_url(),
        _FIRST_STORE_QUERY_HASH: new_sha256_hash(),
        _SECOND_STORE_QUERY_HASH: None,
        SERVICE_BUS_CONNECTION_STRING: None,
        REDIS_PASSWORD: None,
        APP_SERVICE_SITE_NAME: None,
        ALLOY_ENDPOINT: None,
        ELASTICSEARCH_NODE: None,
        ELASTICSEARCH_USERNAME: None,
        ELASTICSEARCH_PASSWORD: None,
    }
    values.update(overrides)
    for key, value in values.items():
        if value is None:
            monkeypatch.delenv(key, raising=False)
        else:
            monkeypatch.setenv(key, value)
    monkeypatch.delenv(DATABASE_URL_ENV, raising=False)


def test_from_config_resolves_all_fields(monkeypatch):
    _set_all_required(monkeypatch)
    settings = Settings.from_config(dotenv_file=MissingDotenv())

    assert settings.oidc_authority == _AUTHORITY
    assert settings.token_key == _TOKEN_KEY
    assert settings.database_url == _DATABASE_URL


def test_from_config_resolves_the_store_endpoint_and_its_query_hashes_in_order(monkeypatch):
    endpoint, first_hash, second_hash = _new_url(), new_sha256_hash(), new_sha256_hash()
    _set_all_required(
        monkeypatch,
        **{
            STORE_GRAPHQL_ENDPOINT: endpoint,
            _FIRST_STORE_QUERY_HASH: first_hash,
            _SECOND_STORE_QUERY_HASH: second_hash,
        },
    )

    settings = Settings.from_config(dotenv_file=MissingDotenv())

    assert settings.store_graphql_endpoint == endpoint
    assert settings.store_query_hashes == (first_hash, second_hash)


def test_from_config_refuses_to_start_without_a_store_query_hash(monkeypatch):
    _set_all_required(monkeypatch, **{_FIRST_STORE_QUERY_HASH: None})

    dotenv_file = MissingDotenv()
    with pytest.raises(ConfigError) as raised:
        Settings.from_config(dotenv_file=dotenv_file)

    assert raised.value.setting == STORE_QUERY_HASH


def test_from_config_refuses_to_start_without_the_store_endpoint(monkeypatch):
    _set_all_required(monkeypatch, **{STORE_GRAPHQL_ENDPOINT: None})

    dotenv_file = MissingDotenv()
    with pytest.raises(ConfigError) as raised:
        Settings.from_config(dotenv_file=dotenv_file)

    assert raised.value.setting == STORE_GRAPHQL_ENDPOINT


def test_from_config_refuses_a_store_endpoint_that_is_not_an_absolute_url(monkeypatch):
    _set_all_required(monkeypatch, **{STORE_GRAPHQL_ENDPOINT: new_identity_sub()})

    dotenv_file = MissingDotenv()
    with pytest.raises(ConfigError) as raised:
        Settings.from_config(dotenv_file=dotenv_file)

    assert raised.value.setting == STORE_GRAPHQL_ENDPOINT


@pytest.mark.parametrize("missing_key", [REDIS_HOST, REDIS_PORT, REDIS_SSL])
def test_from_config_refuses_to_start_without_a_redis_setting(monkeypatch, missing_key):
    _set_all_required(monkeypatch, **{missing_key: None})

    dotenv_file = MissingDotenv()
    with pytest.raises(ConfigError) as raised:
        Settings.from_config(dotenv_file=dotenv_file)

    assert raised.value.setting == missing_key


@pytest.mark.parametrize("invalid_key", [REDIS_PORT, REDIS_SSL])
def test_from_config_refuses_a_redis_setting_it_cannot_parse(monkeypatch, invalid_key):
    _set_all_required(monkeypatch, **{invalid_key: new_identity_sub()})

    dotenv_file = MissingDotenv()
    with pytest.raises(ConfigError) as raised:
        Settings.from_config(dotenv_file=dotenv_file)

    assert raised.value.setting == invalid_key


def test_from_config_refuses_to_start_without_any_service_bus(monkeypatch):
    _set_all_required(monkeypatch, **{SERVICE_BUS_NAMESPACE: None, SERVICE_BUS_CONNECTION_STRING: None})

    dotenv_file = MissingDotenv()
    with pytest.raises(ConfigError) as raised:
        Settings.from_config(dotenv_file=dotenv_file)

    assert raised.value.setting == SERVICE_BUS_NAMESPACE


def test_from_config_accepts_a_service_bus_connection_string_without_a_namespace(monkeypatch):
    connection_string = new_identity_sub()
    _set_all_required(monkeypatch, **{SERVICE_BUS_NAMESPACE: None, SERVICE_BUS_CONNECTION_STRING: connection_string})

    settings = Settings.from_config(dotenv_file=MissingDotenv())

    assert settings.service_bus_connection_string == connection_string


def test_from_config_resolves_redis_settings_when_set(monkeypatch):
    host, password = new_identity_sub(), new_identity_sub()
    port = new_port()
    _set_all_required(
        monkeypatch,
        **{REDIS_HOST: host, REDIS_PORT: str(port), REDIS_PASSWORD: password, REDIS_SSL: TRUE_SPELLING.upper()},
    )

    settings = Settings.from_config(dotenv_file=MissingDotenv())

    assert settings.redis_host == host
    assert settings.redis_port == port
    assert settings.redis_password == password
    assert settings.redis_ssl is True


def test_from_config_leaves_telemetry_off_when_nothing_configures_it_off_app_service(monkeypatch):
    _set_all_required(monkeypatch)

    settings = Settings.from_config(dotenv_file=MissingDotenv())

    assert settings.alloy_endpoint is None
    assert settings.elasticsearch_node is None


def test_from_config_resolves_every_telemetry_setting_on_app_service(monkeypatch):
    telemetry = _telemetry_values()
    _set_all_required(monkeypatch, **{APP_SERVICE_SITE_NAME: new_identity_sub(), **telemetry})

    settings = Settings.from_config(dotenv_file=MissingDotenv())

    assert settings.alloy_endpoint == telemetry[ALLOY_ENDPOINT]
    assert settings.elasticsearch_node == telemetry[ELASTICSEARCH_NODE]
    assert settings.elasticsearch_username == telemetry[ELASTICSEARCH_USERNAME]
    assert settings.elasticsearch_password == telemetry[ELASTICSEARCH_PASSWORD]


@pytest.mark.parametrize("missing_key", _TELEMETRY_KEYS)
def test_from_config_refuses_to_start_on_app_service_without_a_telemetry_setting(monkeypatch, missing_key):
    telemetry = _telemetry_values()
    telemetry[missing_key] = None
    _set_all_required(monkeypatch, **{APP_SERVICE_SITE_NAME: new_identity_sub(), **telemetry})

    dotenv_file = MissingDotenv()
    with pytest.raises(ConfigError) as raised:
        Settings.from_config(dotenv_file=dotenv_file)

    assert raised.value.setting == missing_key


@pytest.mark.parametrize("credential_key", [ELASTICSEARCH_USERNAME, ELASTICSEARCH_PASSWORD])
def test_from_config_refuses_an_elasticsearch_node_without_its_credentials(monkeypatch, credential_key):
    telemetry = _telemetry_values()
    telemetry[credential_key] = None
    _set_all_required(monkeypatch, **telemetry)

    dotenv_file = MissingDotenv()
    with pytest.raises(ConfigError) as raised:
        Settings.from_config(dotenv_file=dotenv_file)

    assert raised.value.setting == credential_key


@pytest.mark.parametrize("url_key", _TELEMETRY_URL_KEYS)
def test_from_config_refuses_a_telemetry_endpoint_that_is_not_an_absolute_url(monkeypatch, url_key):
    telemetry = _telemetry_values()
    telemetry[url_key] = new_identity_sub()
    _set_all_required(monkeypatch, **telemetry)

    dotenv_file = MissingDotenv()
    with pytest.raises(ConfigError) as raised:
        Settings.from_config(dotenv_file=dotenv_file)

    assert raised.value.setting == url_key


@pytest.mark.parametrize("missing_key", [OIDC_AUTHORITY, TOKEN_KEY_ENV])
def test_from_config_raises_config_error_when_required_key_missing(monkeypatch, missing_key):
    _set_all_required(monkeypatch, **{missing_key: None})
    dotenv_file = MissingDotenv()
    with pytest.raises(ConfigError):
        Settings.from_config(dotenv_file=dotenv_file)


def test_from_config_raises_config_error_when_database_url_missing(monkeypatch):
    _set_all_required(monkeypatch, **{CURATOR_DATABASE_URL_ENV: None})
    dotenv_file = MissingDotenv()
    with pytest.raises(ConfigError):
        Settings.from_config(dotenv_file=dotenv_file)


def test_settings_is_frozen(monkeypatch):
    _set_all_required(monkeypatch)
    settings = Settings.from_config(dotenv_file=MissingDotenv())
    with pytest.raises(AttributeError):
        settings.__setattr__(_ANY_FIELD, lowercase_token())
