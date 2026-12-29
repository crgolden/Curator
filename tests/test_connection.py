from __future__ import annotations

import ssl
from typing import Any

import certifi
import pytest
from psycopg.conninfo import conninfo_to_dict
from psycopg_pool import AsyncConnectionPool

from curator.persistence.config import ConfigError
from curator.persistence.connection import (
    CERTIFICATE_VERIFYING_SSL_MODES,
    CURATOR_DATABASE_URL_ENV,
    DATABASE_URL_ENV,
    DEFAULT_ENV_NAMES,
    ENV_NAMES_JOIN,
    MISSING_DATABASE_URL_MESSAGE,
    SSLMODE_PARAM,
    SSLROOTCERT_PARAM,
    VERIFY_FULL_SSL_MODE,
    build_connection_pool,
    resolve_database_url,
    with_root_certificate,
)
from curator.testing.dotenv import DOUBLE_QUOTED_LINE, InMemoryDotenv, MissingDotenv
from curator.testing.generated import (
    DATABASE_URL_WITH_CREDENTIALS,
    NON_VERIFYING_SSL_MODES,
    lowercase_token,
    new_database_url,
    new_port,
)


def _named(**values: Any) -> dict[str, Any]:
    return values


def _url_asking_for(ssl_mode: str) -> str:
    return f"{new_database_url()}?{SSLMODE_PARAM}={ssl_mode}"


def _clear_database_env(monkeypatch) -> None:
    monkeypatch.delenv(CURATOR_DATABASE_URL_ENV, raising=False)
    monkeypatch.delenv(DATABASE_URL_ENV, raising=False)


class _RecordingPoolFactory:
    def __init__(self) -> None:
        self.urls: list[str] = []
        self.options: dict[str, Any] = {}

    def __call__(self, url: str, **options: Any) -> Any:
        self.urls.append(url)
        self.options = options
        return self


def test_build_connection_pool_leaves_opening_to_the_lifespan_and_checks_each_connection_it_hands_out():
    factory = _RecordingPoolFactory()
    url = new_database_url()

    build_connection_pool(url, pool_factory=factory)

    assert factory.urls == [url]
    assert factory.options == _named(open=False, check=AsyncConnectionPool.check_connection)


def test_resolve_database_url_prefers_explicit(monkeypatch):
    explicit = new_database_url()
    monkeypatch.setenv(CURATOR_DATABASE_URL_ENV, new_database_url())
    assert resolve_database_url(explicit) == explicit


def test_resolve_database_url_reads_curator_env_var(monkeypatch):
    _clear_database_env(monkeypatch)
    configured = new_database_url()
    monkeypatch.setenv(CURATOR_DATABASE_URL_ENV, configured)
    assert resolve_database_url(dotenv_file=MissingDotenv()) == configured


def test_resolve_database_url_falls_back_to_generic_env_var(monkeypatch):
    _clear_database_env(monkeypatch)
    configured = new_database_url()
    monkeypatch.setenv(DATABASE_URL_ENV, configured)
    assert resolve_database_url(dotenv_file=MissingDotenv()) == configured


def test_resolve_database_url_reads_dotenv(monkeypatch):
    _clear_database_env(monkeypatch)
    configured = new_database_url()
    dotenv = InMemoryDotenv(DOUBLE_QUOTED_LINE.format(CURATOR_DATABASE_URL_ENV, configured))
    assert resolve_database_url(dotenv_file=dotenv) == configured


def test_resolve_database_url_missing_raises(monkeypatch):
    _clear_database_env(monkeypatch)
    dotenv_file = MissingDotenv()

    with pytest.raises(ConfigError) as refused:
        resolve_database_url(dotenv_file=dotenv_file)

    assert str(refused.value) == MISSING_DATABASE_URL_MESSAGE.format(names=ENV_NAMES_JOIN.join(DEFAULT_ENV_NAMES))


@pytest.mark.parametrize("ssl_mode", sorted(CERTIFICATE_VERIFYING_SSL_MODES))
def test_a_verifying_ssl_mode_is_given_the_certifi_bundle(ssl_mode):
    parameters = conninfo_to_dict(with_root_certificate(_url_asking_for(ssl_mode)))
    assert parameters[SSLMODE_PARAM] == ssl_mode
    assert parameters[SSLROOTCERT_PARAM] == certifi.where()


@pytest.mark.parametrize("ssl_mode", NON_VERIFYING_SSL_MODES)
def test_a_non_verifying_ssl_mode_is_left_exactly_as_configured(ssl_mode):
    url = _url_asking_for(ssl_mode)
    assert with_root_certificate(url) == url


def test_a_url_naming_no_ssl_mode_is_left_exactly_as_configured():
    url = new_database_url()
    assert with_root_certificate(url) == url


def test_a_url_naming_its_own_root_certificate_keeps_it():
    configured_bundle = f"/{lowercase_token()}/{lowercase_token()}"
    url = f"{_url_asking_for(VERIFY_FULL_SSL_MODE)}&{SSLROOTCERT_PARAM}={configured_bundle}"
    assert conninfo_to_dict(with_root_certificate(url))[SSLROOTCERT_PARAM] == configured_bundle


def test_adding_the_bundle_preserves_every_other_connection_parameter():
    configured = _named(
        user=lowercase_token(),
        password=lowercase_token(),
        host=lowercase_token(),
        port=str(new_port()),
        dbname=lowercase_token(),
    )
    url = f"{DATABASE_URL_WITH_CREDENTIALS.format(**configured)}?{SSLMODE_PARAM}={VERIFY_FULL_SSL_MODE}"

    parameters = conninfo_to_dict(with_root_certificate(url))

    added = {SSLMODE_PARAM: VERIFY_FULL_SSL_MODE, SSLROOTCERT_PARAM: certifi.where()}
    assert parameters == configured | added


def test_resolve_database_url_gives_a_verifying_url_the_bundle(monkeypatch):
    _clear_database_env(monkeypatch)
    monkeypatch.setenv(CURATOR_DATABASE_URL_ENV, _url_asking_for(VERIFY_FULL_SSL_MODE))

    resolved = resolve_database_url(dotenv_file=MissingDotenv())

    assert conninfo_to_dict(resolved)[SSLROOTCERT_PARAM] == certifi.where()


def test_the_named_bundle_is_a_readable_file_holding_certificates():
    assert ssl.create_default_context(cafile=certifi.where()).get_ca_certs()
