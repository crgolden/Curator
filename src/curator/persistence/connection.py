from __future__ import annotations

from collections.abc import Callable
from typing import Any, Final

import certifi
from psycopg.conninfo import conninfo_to_dict, make_conninfo
from psycopg_pool import AsyncConnectionPool

from curator.persistence.config import ConfigError, DotenvFile, resolve_setting

CURATOR_DATABASE_URL_ENV: Final = "CURATOR_DATABASE_URL"
DATABASE_URL_ENV: Final = "DATABASE_URL"
DEFAULT_ENV_NAMES: Final[tuple[str, ...]] = (CURATOR_DATABASE_URL_ENV, DATABASE_URL_ENV)
ENV_NAMES_JOIN: Final = ", "
MISSING_DATABASE_URL_MESSAGE: Final = (
    "No database URL found. Set one of {names} as an environment variable or in a .env file, e.g. "
    "postgresql://curator_app:<password>@crgolden.com:5432/curator?sslmode=verify-full."
)

SSLMODE_PARAM: Final = "sslmode"
SSLROOTCERT_PARAM: Final = "sslrootcert"
VERIFY_CA_SSL_MODE: Final = "verify-ca"
VERIFY_FULL_SSL_MODE: Final = "verify-full"
CERTIFICATE_VERIFYING_SSL_MODES: Final[frozenset[str]] = frozenset({VERIFY_CA_SSL_MODE, VERIFY_FULL_SSL_MODE})


def resolve_database_url(
    explicit: str | None = None,
    *,
    dotenv_file: DotenvFile | None = None,
    env_names: tuple[str, ...] = DEFAULT_ENV_NAMES,
) -> str:
    value = resolve_setting(explicit, env_names=env_names, dotenv_file=dotenv_file)
    if value:
        return with_root_certificate(value)

    raise ConfigError(MISSING_DATABASE_URL_MESSAGE.format(names=ENV_NAMES_JOIN.join(env_names)))


def with_root_certificate(url: str) -> str:
    parameters = conninfo_to_dict(url)
    if parameters.get(SSLMODE_PARAM) not in CERTIFICATE_VERIFYING_SSL_MODES or parameters.get(SSLROOTCERT_PARAM):
        return url

    return make_conninfo(url, **{SSLROOTCERT_PARAM: certifi.where()})


def build_connection_pool(
    database_url: str,
    pool_factory: Callable[..., AsyncConnectionPool[Any]] = AsyncConnectionPool,
) -> AsyncConnectionPool[Any]:
    return pool_factory(database_url, open=False, check=AsyncConnectionPool.check_connection)
