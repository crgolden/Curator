from __future__ import annotations

from dataclasses import astuple

import pytest

from curator.persistence.enrichment_keys_repository import (
    CLEARS_OPENCRITIC_REJECTION,
    CLEARS_RAWG_REJECTION,
    DELETE_OPENCRITIC_KEY_SQL,
    DELETE_RAWG_KEY_SQL,
    GET_KEY_MATERIAL_SQL,
    GET_KEY_STATUS_SQL,
    MARK_OPENCRITIC_KEY_REJECTED_SQL,
    MARK_RAWG_KEY_REJECTED_SQL,
    NOTHING_CONFIGURED,
    UPSERT_OPENCRITIC_KEY_SQL,
    UPSERT_RAWG_KEY_SQL,
    EnrichmentKeysRepository,
    EnrichmentKeyStatus,
)
from curator.testing.generated import new_identity_sub, new_opaque_token, new_utc_instant


class FakeCursor:
    def __init__(self, connection: FakeConnection) -> None:
        self._connection = connection

    async def execute(self, sql, params=None):
        self._connection.executed.append((sql, params))

    async def fetchone(self):
        return self._connection.fetchone_result

    async def __aenter__(self):
        return self

    async def __aexit__(self, exc_type, exc, tb):
        return False


class FakeConnection:
    def __init__(self, fetchone_result=None) -> None:
        self.executed: list[tuple[str, tuple | None]] = []
        self.fetchone_result = fetchone_result

    def cursor(self):
        return FakeCursor(self)

    async def __aenter__(self):
        return self

    async def __aexit__(self, exc_type, exc, tb):
        return False


class FakePool:
    def __init__(self, fetchone_result=None) -> None:
        self._fetchone_result = fetchone_result
        self.connections: list[FakeConnection] = []

    def connection(self) -> FakeConnection:
        conn = FakeConnection(fetchone_result=self._fetchone_result)
        self.connections.append(conn)
        return conn


def _encrypted_key() -> bytes:
    return new_opaque_token().encode()


async def test_get_status_reports_nothing_configured_when_no_row():
    repo = EnrichmentKeysRepository(FakePool(fetchone_result=None))

    assert await repo.get_status(new_identity_sub()) == NOTHING_CONFIGURED


def test_the_status_of_a_user_with_no_row_holds_no_value():
    assert not any(astuple(NOTHING_CONFIGURED))


async def test_get_status_maps_row():
    sub = new_identity_sub()
    rawg_added, opencritic_added = new_utc_instant(), new_utc_instant()
    pool = FakePool(fetchone_result=(_encrypted_key(), _encrypted_key(), rawg_added, opencritic_added, None, None))
    repo = EnrichmentKeysRepository(pool)

    assert await repo.get_status(sub) == EnrichmentKeyStatus(
        rawg_configured=True,
        opencritic_configured=True,
        rawg_added_at=rawg_added,
        opencritic_added_at=opencritic_added,
    )
    assert pool.connections[0].executed == [(GET_KEY_STATUS_SQL, (sub,))]


async def test_get_status_treats_null_column_as_not_configured():
    opencritic_added = new_utc_instant()
    repo = EnrichmentKeysRepository(
        FakePool(fetchone_result=(None, _encrypted_key(), None, opencritic_added, None, None))
    )

    assert await repo.get_status(new_identity_sub()) == EnrichmentKeyStatus(
        rawg_configured=False, opencritic_configured=True, rawg_added_at=None, opencritic_added_at=opencritic_added
    )


async def test_get_status_maps_each_rejection_to_its_own_provider():
    added = new_utc_instant()
    rawg_rejected, opencritic_rejected = new_utc_instant(), new_utc_instant()
    repo = EnrichmentKeysRepository(
        FakePool(fetchone_result=(_encrypted_key(), _encrypted_key(), added, added, rawg_rejected, opencritic_rejected))
    )

    status = await repo.get_status(new_identity_sub())

    assert status.rawg_configured is True
    assert status.opencritic_configured is True
    assert status.rawg_key_rejected_at == rawg_rejected
    assert status.opencritic_key_rejected_at == opencritic_rejected


async def test_get_decrypted_key_material_returns_none_none_when_no_row():
    repo = EnrichmentKeysRepository(FakePool(fetchone_result=None))

    assert await repo.get_decrypted_key_material(new_identity_sub()) == (None, None)


async def test_get_decrypted_key_material_returns_raw_bytes():
    sub = new_identity_sub()
    rawg_key = _encrypted_key()
    pool = FakePool(fetchone_result=(rawg_key, None))
    repo = EnrichmentKeysRepository(pool)

    assert await repo.get_decrypted_key_material(sub) == (rawg_key, None)
    assert pool.connections[0].executed == [(GET_KEY_MATERIAL_SQL, (sub,))]


@pytest.mark.parametrize(
    ("upsert", "expected_sql", "clears_rejection"),
    [
        (EnrichmentKeysRepository.upsert_rawg_key, UPSERT_RAWG_KEY_SQL, CLEARS_RAWG_REJECTION),
        (EnrichmentKeysRepository.upsert_opencritic_key, UPSERT_OPENCRITIC_KEY_SQL, CLEARS_OPENCRITIC_REJECTION),
    ],
)
async def test_saving_a_key_clears_that_providers_rejection(upsert, expected_sql, clears_rejection):
    sub = new_identity_sub()
    key = _encrypted_key()
    pool = FakePool()

    await upsert(EnrichmentKeysRepository(pool), sub, key)

    assert clears_rejection in expected_sql
    assert pool.connections[0].executed == [(expected_sql, (sub, key))]


@pytest.mark.parametrize(
    ("write", "expected_sql"),
    [
        (EnrichmentKeysRepository.mark_rawg_key_rejected, MARK_RAWG_KEY_REJECTED_SQL),
        (EnrichmentKeysRepository.mark_opencritic_key_rejected, MARK_OPENCRITIC_KEY_REJECTED_SQL),
        (EnrichmentKeysRepository.delete_rawg_key, DELETE_RAWG_KEY_SQL),
        (EnrichmentKeysRepository.delete_opencritic_key, DELETE_OPENCRITIC_KEY_SQL),
    ],
)
async def test_each_rejection_and_removal_runs_its_own_providers_statement(write, expected_sql):
    sub = new_identity_sub()
    pool = FakePool()

    await write(EnrichmentKeysRepository(pool), sub)

    assert pool.connections[0].executed == [(expected_sql, (sub,))]
