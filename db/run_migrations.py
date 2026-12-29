from __future__ import annotations

import os
import sys
from collections.abc import Callable, Mapping, Sequence
from pathlib import Path
from typing import Any, Final

import console_io
import psycopg

MAIN_MODULE: Final = "__main__"
MIGRATIONS_DIR: Final = Path(__file__).parent / "migrations"
MIGRATION_FILES: Final = "*.sql"
MIGRATION_ENCODING: Final = "utf-8"
DATABASE_URL_VARIABLE: Final = "CURATOR_MIGRATIONS_DATABASE_URL"
MIGRATIONS_ADVISORY_LOCK_CLASS: Final = 6
MIGRATIONS_ADVISORY_LOCK_KEY: Final = 0
MIGRATIONS_LOCK_SQL: Final = "SELECT pg_advisory_lock(%s, %s)"
CREATE_SCHEMA_MIGRATIONS_SQL: Final = (
    "CREATE TABLE IF NOT EXISTS schema_migrations "
    "(filename TEXT PRIMARY KEY, applied_at TIMESTAMPTZ NOT NULL DEFAULT now())"
)
APPLIED_MIGRATIONS_SQL: Final = "SELECT filename FROM schema_migrations"
RECORD_MIGRATION_SQL: Final = "INSERT INTO schema_migrations (filename) VALUES (%s)"
SKIPPED_LINE: Final = "skip (already applied): {filename}"
APPLYING_LINE: Final = "applying: {filename}"
APPLIED_LINE: Final = "applied: {filename}"
USAGE_LINE: Final = f"Usage: python run_migrations.py <database_url>, or set {DATABASE_URL_VARIABLE}"
USAGE_EXIT_CODE: Final = 2


def database_url_from(arguments: Sequence[str], environment: Mapping[str, str]) -> str | None:
    if len(arguments) == 1:
        return arguments[0]
    if arguments:
        return None
    value = environment.get(DATABASE_URL_VARIABLE)
    return value if value is not None and value.strip() else None


def run_migrations(
    database_url: str,
    *,
    migrations: Path = MIGRATIONS_DIR,
    connect: Callable[..., Any] = psycopg.connect,
) -> None:
    with connect(database_url, autocommit=True) as conn, conn.cursor() as cur:
        cur.execute(MIGRATIONS_LOCK_SQL, (MIGRATIONS_ADVISORY_LOCK_CLASS, MIGRATIONS_ADVISORY_LOCK_KEY))
        cur.execute(CREATE_SCHEMA_MIGRATIONS_SQL)
        cur.execute(APPLIED_MIGRATIONS_SQL)
        applied = {filename for (filename,) in cur.fetchall()}

        for migration_file in sorted(migrations.glob(MIGRATION_FILES)):
            if migration_file.name in applied:
                console_io.show(SKIPPED_LINE.format(filename=migration_file.name))
                continue
            console_io.show(APPLYING_LINE.format(filename=migration_file.name))
            with conn.transaction():
                cur.execute(migration_file.read_text(encoding=MIGRATION_ENCODING))
                cur.execute(RECORD_MIGRATION_SQL, (migration_file.name,))
            console_io.show(APPLIED_LINE.format(filename=migration_file.name))


def main() -> None:
    database_url = database_url_from(sys.argv[1:], os.environ)
    if database_url is None:
        console_io.warn(USAGE_LINE)
        raise SystemExit(USAGE_EXIT_CODE)
    run_migrations(database_url)


if __name__ == MAIN_MODULE:
    main()
