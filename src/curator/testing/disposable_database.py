from __future__ import annotations

from typing import Final, Literal

TEST_DATABASE_SUFFIX: Final = "_test"
TRIAGE_DATABASE_SUFFIX: Final = "_triage"
TEST_DATABASE_URL_VARIABLE: Final = "CURATOR_TEST_DATABASE_URL"
NO_TEST_DATABASE_MESSAGE: Final = (
    TEST_DATABASE_URL_VARIABLE + " is not set; schema integration tests run only against an explicitly "
    "configured disposable PostgreSQL database. See TESTING.md."
)
NOT_DISPOSABLE_MESSAGE: Final = (
    TEST_DATABASE_URL_VARIABLE + " names {database!r}, which is not a *_test or *_triage database. "
    "The schema tests migrate and commit, so pointing them at the exploratory 'curator' database would "
    "alter the data kept there for manual work. See TESTING.md."
)
SCHEMA_TEST_GROUP: Final = "schema"
ONCE_PER_RUN: Final[Literal["session"]] = "session"


def is_disposable_database(database: str | None) -> bool:
    return database is not None and database.casefold().endswith((TEST_DATABASE_SUFFIX, TRIAGE_DATABASE_SUFFIX))
