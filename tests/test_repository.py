from __future__ import annotations

import random
from dataclasses import astuple

import pytest

from curator.persistence.repository import (
    DELETE_LINK_SQL,
    DELETE_USER_SQL,
    GET_LINK_SQL,
    SET_LINK_ACCOUNT_SQL,
    SET_PSN_PREFERENCES_SQL,
    TOUCH_LINK_VERIFIED_SQL,
    TOUCH_LOGIN_SQL,
    UPSERT_LINK_SQL,
    UPSERT_USER_SQL,
    USER_CREATED_AT_SQL,
    USER_EXISTS_SQL,
    LinkRecord,
    Repository,
)
from curator.testing.generated import new_account_id, new_identity_sub, new_opaque_token, new_utc_instant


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


async def _executed_by(call):
    pool = FakePool()
    await call(Repository(pool))
    [connection] = pool.connections
    return connection.executed


def _flag():
    return random.choice([True, False])


@pytest.mark.parametrize(
    ("method", "statement"),
    [
        (Repository.upsert_user, UPSERT_USER_SQL),
        (Repository.touch_login, TOUCH_LOGIN_SQL),
        (Repository.delete_user, DELETE_USER_SQL),
        (Repository.touch_link_verified, TOUCH_LINK_VERIFIED_SQL),
        (Repository.delete_link, DELETE_LINK_SQL),
    ],
)
async def test_a_write_keyed_by_the_user_alone_runs_its_one_statement(method, statement):
    sub = new_identity_sub()

    assert await _executed_by(lambda repo: method(repo, sub)) == [(statement, (sub,))]


async def test_a_user_with_a_row_exists():
    sub = new_identity_sub()
    pool = FakePool(fetchone_result=(sub,))

    assert await Repository(pool).user_exists(sub) is True

    [connection] = pool.connections
    assert connection.executed == [(USER_EXISTS_SQL, (sub,))]


async def test_control_a_user_with_no_row_does_not_exist():
    assert await Repository(FakePool()).user_exists(new_identity_sub()) is False


async def test_get_created_at_returns_the_stored_instant():
    sub, created_at = new_identity_sub(), new_utc_instant()
    pool = FakePool(fetchone_result=(created_at,))

    assert await Repository(pool).get_created_at(sub) == created_at

    [connection] = pool.connections
    assert connection.executed == [(USER_CREATED_AT_SQL, (sub,))]


async def test_get_created_at_is_none_when_the_user_has_no_row():
    assert await Repository(FakePool()).get_created_at(new_identity_sub()) is None


async def test_get_link_returns_none_when_no_row():
    assert await Repository(FakePool()).get_link(new_identity_sub()) is None


async def test_get_link_maps_row_to_link_record():
    sub = new_identity_sub()
    stored = LinkRecord(
        psn_account_id=new_account_id(),
        token_response_enc=new_opaque_token().encode(),
        access_token_expires_at=new_utc_instant(),
        refresh_token_expires_at=new_utc_instant(),
        linked_at=new_utc_instant(),
        updated_at=new_utc_instant(),
        last_verified_at=new_utc_instant(),
        harvest_trophies=_flag(),
        harvest_identity=_flag(),
        harvest_presence=_flag(),
        harvest_devices=_flag(),
        allow_friend_writes=_flag(),
        allow_chat_writes=_flag(),
    )
    pool = FakePool(fetchone_result=astuple(stored))

    assert await Repository(pool).get_link(sub) == stored

    [connection] = pool.connections
    assert connection.executed == [(GET_LINK_SQL, (sub,))]


async def test_upsert_link_stores_the_token_and_the_account_it_was_given():
    sub, psn_account_id = new_identity_sub(), new_account_id()
    token_response_enc = new_opaque_token().encode()
    access_expires, refresh_expires = new_utc_instant(), new_utc_instant()

    executed = await _executed_by(
        lambda repo: repo.upsert_link(
            sub, token_response_enc, access_expires, refresh_expires, psn_account_id=psn_account_id
        )
    )

    assert executed == [(UPSERT_LINK_SQL, (sub, psn_account_id, token_response_enc, access_expires, refresh_expires))]


async def test_upsert_link_defaults_psn_account_id_to_none():
    sub, token_response_enc = new_identity_sub(), new_opaque_token().encode()

    executed = await _executed_by(lambda repo: repo.upsert_link(sub, token_response_enc, None, None))

    assert executed == [(UPSERT_LINK_SQL, (sub, None, token_response_enc, None, None))]


async def test_set_link_account_records_the_account():
    sub, psn_account_id = new_identity_sub(), new_account_id()

    executed = await _executed_by(lambda repo: repo.set_link_account(sub, psn_account_id))

    assert executed == [(SET_LINK_ACCOUNT_SQL, (psn_account_id, sub))]


async def test_set_psn_preferences_writes_every_capability_flag_in_one_statement():
    sub = new_identity_sub()
    trophies, identity, presence, devices = _flag(), _flag(), _flag(), _flag()
    friend_writes, chat_writes = _flag(), _flag()

    executed = await _executed_by(
        lambda repo: repo.set_psn_preferences(
            sub,
            harvest_trophies=trophies,
            harvest_identity=identity,
            harvest_presence=presence,
            harvest_devices=devices,
            allow_friend_writes=friend_writes,
            allow_chat_writes=chat_writes,
        )
    )

    assert executed == [
        (SET_PSN_PREFERENCES_SQL, (trophies, identity, presence, devices, friend_writes, chat_writes, sub))
    ]


async def test_set_psn_preferences_defaults_write_flags_off_when_caller_omits_them():
    sub = new_identity_sub()

    executed = await _executed_by(
        lambda repo: repo.set_psn_preferences(
            sub, harvest_trophies=True, harvest_identity=True, harvest_presence=True, harvest_devices=True
        )
    )

    assert executed == [(SET_PSN_PREFERENCES_SQL, (True, True, True, True, False, False, sub))]


async def test_each_method_call_checks_out_its_own_connection():
    sub = new_identity_sub()
    pool = FakePool()
    repo = Repository(pool)

    await repo.upsert_user(sub)
    await repo.touch_login(sub)

    assert [connection.executed for connection in pool.connections] == [
        [(UPSERT_USER_SQL, (sub,))],
        [(TOUCH_LOGIN_SQL, (sub,))],
    ]
