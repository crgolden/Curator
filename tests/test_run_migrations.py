from __future__ import annotations

import importlib.util
from types import ModuleType

from curator.testing.generated import lowercase_token, new_blank
from curator.testing.repository_files import RUN_MIGRATIONS_SCRIPT


def _load_run_migrations_module() -> ModuleType:
    spec = importlib.util.spec_from_file_location(lowercase_token(), RUN_MIGRATIONS_SCRIPT)
    assert spec is not None
    assert spec.loader is not None
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


RUN_MIGRATIONS = _load_run_migrations_module()


def test_the_argument_names_the_database_even_when_the_variable_is_set() -> None:
    argument = lowercase_token()

    resolved = RUN_MIGRATIONS.database_url_from([argument], {RUN_MIGRATIONS.DATABASE_URL_VARIABLE: lowercase_token()})

    assert resolved == argument


def test_with_no_argument_the_variable_names_the_database() -> None:
    variable = lowercase_token()

    resolved = RUN_MIGRATIONS.database_url_from([], {RUN_MIGRATIONS.DATABASE_URL_VARIABLE: variable})

    assert resolved == variable


def test_with_no_argument_and_no_variable_there_is_no_database() -> None:
    assert RUN_MIGRATIONS.database_url_from([], {}) is None


def test_a_blank_variable_names_no_database() -> None:
    assert RUN_MIGRATIONS.database_url_from([], {RUN_MIGRATIONS.DATABASE_URL_VARIABLE: new_blank()}) is None


def test_two_arguments_name_no_database() -> None:
    assert RUN_MIGRATIONS.database_url_from([lowercase_token(), lowercase_token()], {}) is None


class _RecordingCursor:
    def __init__(self, statements: list[tuple[str, object]], applied: list[str]) -> None:
        self._statements = statements
        self._applied = applied

    def __enter__(self) -> _RecordingCursor:
        return self

    def __exit__(self, *_: object) -> None:
        return None

    def execute(self, statement: str, parameters: object = None) -> None:
        self._statements.append((statement, parameters))

    def fetchall(self) -> list[tuple[str]]:
        return [(name,) for name in self._applied]


class _RecordingConnection:
    def __init__(self, statements: list[tuple[str, object]], applied: list[str]) -> None:
        self._cursor = _RecordingCursor(statements, applied)

    def __enter__(self) -> _RecordingConnection:
        return self

    def __exit__(self, *_: object) -> None:
        return None

    def cursor(self) -> _RecordingCursor:
        return self._cursor

    def transaction(self) -> _RecordingConnection:
        return self


class _InMemoryMigration:
    def __init__(self) -> None:
        self.name = lowercase_token()
        self.sql = lowercase_token()

    def read_text(self, encoding: str) -> str:
        return self.sql.encode(encoding).decode(encoding)


class _InMemoryMigrations:
    def __init__(self, *files: _InMemoryMigration) -> None:
        self._files = files

    def glob(self, _pattern: str) -> tuple[_InMemoryMigration, ...]:
        return self._files


def _run_against_a_recording_database(migration: _InMemoryMigration, applied: list[str]) -> list[tuple[str, object]]:
    statements: list[tuple[str, object]] = []
    RUN_MIGRATIONS.run_migrations(
        lowercase_token(),
        migrations=_InMemoryMigrations(migration),
        connect=lambda *_, **__: _RecordingConnection(statements, applied),
    )
    return statements


def _opening_statements() -> list[tuple[str, object]]:
    lock = (RUN_MIGRATIONS.MIGRATIONS_ADVISORY_LOCK_CLASS, RUN_MIGRATIONS.MIGRATIONS_ADVISORY_LOCK_KEY)
    return [
        (RUN_MIGRATIONS.MIGRATIONS_LOCK_SQL, lock),
        (RUN_MIGRATIONS.CREATE_SCHEMA_MIGRATIONS_SQL, None),
        (RUN_MIGRATIONS.APPLIED_MIGRATIONS_SQL, None),
    ]


def test_a_run_takes_the_lock_first_then_applies_and_records_a_new_migration() -> None:
    migration = _InMemoryMigration()

    statements = _run_against_a_recording_database(migration, [])

    assert statements == [
        *_opening_statements(),
        (migration.sql, None),
        (RUN_MIGRATIONS.RECORD_MIGRATION_SQL, (migration.name,)),
    ]


def test_a_run_skips_a_migration_already_applied() -> None:
    migration = _InMemoryMigration()

    assert _run_against_a_recording_database(migration, [migration.name]) == _opening_statements()
