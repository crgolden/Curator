from __future__ import annotations

from dataclasses import astuple
from uuid import UUID

import pytest

from curator.persistence.follow_repository import (
    COUNT_FOLLOWERS_SQL,
    COUNT_FOLLOWING_SQL,
    FOLLOW_SQL,
    IS_FOLLOWING_SQL,
    LIST_FOLLOWERS_SQL,
    LIST_FOLLOWING_SQL,
    NEWEST_FIRST,
    UNFOLLOW_SQL,
    FollowEdge,
    FollowRepository,
)
from curator.persistence.profile_link_repository import (
    DELETE_USER_LINK_SQL,
    HANDLE_PLACEHOLDER,
    LIST_LINK_SITES_SQL,
    LIST_USER_LINKS_SQL,
    UPSERT_USER_LINK_SQL,
    ProfileLink,
    ProfileLinkRepository,
    ProfileLinkSite,
)
from curator.persistence.profile_repository import (
    EVERYTHING_HIDDEN,
    GET_PROFILE_SETTINGS_SQL,
    UPSERT_PROFILE_SETTINGS_SQL,
    ProfileRepository,
    ProfileSettings,
)
from curator.query_params import NO_OFFSET
from curator.testing.generated import (
    lowercase_token,
    new_endpoint_url,
    new_flag,
    new_identity_sub,
    new_positive_count,
    new_profile_handle,
    new_utc_instant,
)

NO_ROWS_AFFECTED = 0
ONE_ROW_AFFECTED = 1


class FakeCursor:
    def __init__(self, connection: FakeConnection) -> None:
        self._connection = connection
        self.rowcount = connection.rowcount

    async def execute(self, sql, params=None):
        self._connection.executed.append((sql, params))

    async def fetchone(self):
        return self._connection.fetchone_result

    async def fetchall(self):
        return self._connection.fetchall_result

    async def __aenter__(self):
        return self

    async def __aexit__(self, exc_type, exc, tb):
        return False


class FakeConnection:
    def __init__(self, fetchone_result, fetchall_result, rowcount) -> None:
        self.executed: list[tuple[str, tuple | None]] = []
        self.fetchone_result = fetchone_result
        self.fetchall_result = fetchall_result
        self.rowcount = rowcount

    def cursor(self):
        return FakeCursor(self)

    async def __aenter__(self):
        return self

    async def __aexit__(self, exc_type, exc, tb):
        return False


class FakePool:
    def __init__(self, fetchone_result=None, fetchall_result=(), rowcount=NO_ROWS_AFFECTED) -> None:
        self._fetchone_result = fetchone_result
        self._fetchall_result = fetchall_result
        self._rowcount = rowcount
        self.connections: list[FakeConnection] = []

    def connection(self) -> FakeConnection:
        conn = FakeConnection(self._fetchone_result, self._fetchall_result, self._rowcount)
        self.connections.append(conn)
        return conn


def _site() -> ProfileLinkSite:
    return ProfileLinkSite(
        site_key=lowercase_token(),
        display_name=lowercase_token(),
        url_template=f"{new_endpoint_url()}/{HANDLE_PLACEHOLDER}",
        sort_order=new_positive_count(),
    )


async def test_get_settings_hides_everything_when_no_row():
    repo = ProfileRepository(FakePool(fetchone_result=None))

    assert await repo.get_settings(new_identity_sub()) == EVERYTHING_HIDDEN


def test_the_settings_of_a_user_with_no_row_show_nothing():
    assert not any(astuple(EVERYTHING_HIDDEN))


async def test_get_settings_maps_row():
    sub = new_identity_sub()
    is_public, show_library, show_collections = new_flag(), new_flag(), new_flag()
    show_trophies, show_identity = new_flag(), new_flag()
    pool = FakePool(fetchone_result=(is_public, show_library, show_collections, show_trophies, show_identity))
    repo = ProfileRepository(pool)

    assert await repo.get_settings(sub) == ProfileSettings(
        is_public=is_public,
        show_library=show_library,
        show_collections=show_collections,
        show_trophies=show_trophies,
        show_identity=show_identity,
    )
    assert pool.connections[0].executed == [(GET_PROFILE_SETTINGS_SQL, (sub,))]


async def test_upsert_settings_round_trips_every_field():
    sub = new_identity_sub()
    is_public, show_library, show_collections = new_flag(), new_flag(), new_flag()
    show_trophies, show_identity = new_flag(), new_flag()
    pool = FakePool()
    repo = ProfileRepository(pool)

    await repo.upsert_settings(
        sub,
        is_public=is_public,
        show_library=show_library,
        show_collections=show_collections,
        show_trophies=show_trophies,
        show_identity=show_identity,
    )

    params = (sub, is_public, show_library, show_collections, show_trophies, show_identity)
    assert pool.connections[0].executed == [(UPSERT_PROFILE_SETTINGS_SQL, params)]


async def test_follow_runs_the_follow_statement_for_the_pair():
    follower = new_identity_sub()
    followed = new_identity_sub()
    pool = FakePool()
    repo = FollowRepository(pool)

    await repo.follow(follower, followed)

    assert pool.connections[0].executed == [(FOLLOW_SQL, (follower, followed))]


async def test_unfollow_returns_true_when_a_row_was_removed():
    follower = new_identity_sub()
    followed = new_identity_sub()
    pool = FakePool(rowcount=ONE_ROW_AFFECTED)
    repo = FollowRepository(pool)

    removed = await repo.unfollow(follower, followed)

    assert removed is True
    assert pool.connections[0].executed == [(UNFOLLOW_SQL, (follower, followed))]


async def test_unfollow_returns_false_when_nothing_was_removed():
    repo = FollowRepository(FakePool(rowcount=NO_ROWS_AFFECTED))

    assert await repo.unfollow(new_identity_sub(), new_identity_sub()) is False


async def test_is_following_true_when_row_exists():
    follower = new_identity_sub()
    followed = new_identity_sub()
    pool = FakePool(fetchone_result=(new_positive_count(),))
    repo = FollowRepository(pool)

    assert await repo.is_following(follower, followed) is True
    assert pool.connections[0].executed == [(IS_FOLLOWING_SQL, (follower, followed))]


async def test_is_following_false_when_no_row():
    repo = FollowRepository(FakePool(fetchone_result=None))

    assert await repo.is_following(new_identity_sub(), new_identity_sub()) is False


@pytest.mark.parametrize(
    ("count_edges", "expected_sql"),
    [
        (FollowRepository.follower_count, COUNT_FOLLOWERS_SQL),
        (FollowRepository.following_count, COUNT_FOLLOWING_SQL),
    ],
)
async def test_each_count_runs_its_own_statement(count_edges, expected_sql):
    sub = new_identity_sub()
    count = new_positive_count()
    pool = FakePool(fetchone_result=(count,))

    assert await count_edges(FollowRepository(pool), sub) == count
    assert pool.connections[0].executed == [(expected_sql, (sub,))]


LISTINGS = [
    (FollowRepository.list_followers, LIST_FOLLOWERS_SQL),
    (FollowRepository.list_following, LIST_FOLLOWING_SQL),
]


@pytest.mark.parametrize(("list_edges", "expected_sql"), LISTINGS)
async def test_each_listing_keeps_the_stored_order_and_respects_the_page(list_edges, expected_sql):
    sub = new_identity_sub()
    first_sub, first_at = new_identity_sub(), new_utc_instant()
    second_sub, second_at = new_identity_sub(), new_utc_instant()
    limit = new_positive_count()
    offset = new_positive_count()
    pool = FakePool(fetchall_result=[(UUID(first_sub), first_at), (UUID(second_sub), second_at)])

    edges = await list_edges(FollowRepository(pool), sub, limit=limit, offset=offset)

    assert edges == [FollowEdge(sub=first_sub, followed_at=first_at), FollowEdge(sub=second_sub, followed_at=second_at)]
    assert pool.connections[0].executed == [(expected_sql, (sub, limit, offset))]


@pytest.mark.parametrize(("list_edges", "expected_sql"), LISTINGS)
async def test_each_listing_starts_at_the_newest_edge(list_edges, expected_sql):
    sub = new_identity_sub()
    limit = new_positive_count()
    pool = FakePool()

    await list_edges(FollowRepository(pool), sub, limit=limit)

    assert NEWEST_FIRST in expected_sql
    assert pool.connections[0].executed == [(expected_sql, (sub, limit, NO_OFFSET))]


async def test_list_sites_maps_every_site():
    sites = [_site(), _site()]
    pool = FakePool(fetchall_result=[astuple(site) for site in sites])

    assert await ProfileLinkRepository(pool).list_sites() == sites
    assert pool.connections[0].executed == [(LIST_LINK_SITES_SQL, None)]


async def test_a_listed_link_carries_the_url_its_site_template_gives_the_handle():
    sub = new_identity_sub()
    site_root = new_endpoint_url()
    site_key, display_name, handle = lowercase_token(), lowercase_token(), new_profile_handle()
    pool = FakePool(fetchall_result=[(site_key, display_name, handle, f"{site_root}/{HANDLE_PLACEHOLDER}")])

    links = await ProfileLinkRepository(pool).list_for_user(sub)

    assert links == [
        ProfileLink(site_key=site_key, display_name=display_name, handle=handle, url=f"{site_root}/{handle}")
    ]
    assert pool.connections[0].executed == [(LIST_USER_LINKS_SQL, (sub,))]


async def test_upsert_link_stores_the_handle_for_the_site():
    sub, site_key, handle = new_identity_sub(), lowercase_token(), new_profile_handle()
    pool = FakePool()

    await ProfileLinkRepository(pool).upsert_link(sub, site_key, handle)

    assert pool.connections[0].executed == [(UPSERT_USER_LINK_SQL, (sub, site_key, handle))]


async def test_delete_link_removes_the_callers_link_for_the_site():
    sub, site_key = new_identity_sub(), lowercase_token()
    pool = FakePool()

    await ProfileLinkRepository(pool).delete_link(sub, site_key)

    assert pool.connections[0].executed == [(DELETE_USER_LINK_SQL, (sub, site_key))]
