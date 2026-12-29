from __future__ import annotations

from collections import deque
from contextlib import asynccontextmanager
from datetime import datetime, timedelta

from curator.catalog.ps_plus_repository import PsPlusCategory, PsPlusTier
from curator.catalog.ps_plus_walk_service import PsPlusWalkService
from curator.catalog.stopped_reason import WalkStoppedReason
from curator.catalog.store_backfill_service import PAGE_SIZE
from curator.psn._product_node import PRICE_KEY
from curator.psn.store_client import (
    FULL_GAME_CLASSIFICATION,
    StoreCategoryPage,
    StoreProduct,
    StoreQueryRotatedError,
)
from curator.psn.title_platform import ConsolePlatform
from curator.query_params import NO_OFFSET
from curator.testing.generated import (
    lowercase_token,
    new_category_id,
    new_facet_key,
    new_game_title,
    new_positive_count,
    new_ps4_title_id,
    new_reporting_name,
    new_small_count,
    new_store_product_id,
    new_utc_instant,
    new_walk_id,
)
from curator.testing.outside_values import NO_DELAY_SECONDS, UPSELL_TEXT_KEY

_PREFIX = new_facet_key()
_OTHER_PREFIX = new_facet_key()
_TIER, _OTHER_TIER = PsPlusTier
_FIRST_CALL = 1
_NO_COVERS_CACHED = 0
_NO_SHORTFALL = 0
_SINGLE_PAGE = 1


def category(prefix=_PREFIX, tier=_TIER):
    return PsPlusCategory(
        category_id=new_category_id(), tier=tier, locale=lowercase_token(), reporting_name_prefix=prefix
    )


def product(title_id=None, *, raw=None):
    title_id = title_id or new_ps4_title_id()
    return StoreProduct(
        product_id=new_store_product_id(title_id),
        name=new_game_title(),
        platforms=(ConsolePlatform.PS4,),
        np_title_id=title_id,
        cover_image_url=None,
        classification=FULL_GAME_CLASSIFICATION,
        raw=raw or {},
    )


def page(products, *, offset=NO_OFFSET, is_last=False, total=None, reporting_name=None, prefix=_PREFIX):
    return StoreCategoryPage(
        products=tuple(products),
        total_count=len(products) if total is None else total,
        offset=offset,
        is_last=is_last,
        reporting_name=reporting_name or new_reporting_name(prefix),
    )


class FakeStoreClient:
    def __init__(self, pages, *, raise_on_page=None):
        self._pages = deque(pages)
        self._raise_on_page = raise_on_page
        self.calls: list[tuple[str, int, int]] = []

    async def category_page(self, category_id, *, offset=NO_OFFSET, size, filter_by=()):
        self.calls.append((category_id, offset, size))
        if self._raise_on_page is not None and len(self.calls) == self._raise_on_page:
            raise StoreQueryRotatedError(lowercase_token())
        return self._pages.popleft()


class FakeWalkWriter:
    def __init__(self):
        self.walk_id = new_walk_id()
        self.recorded: list[list[StoreProduct]] = []
        self.completed: list[tuple[str, datetime, int, int]] = []
        self.departures: list[tuple[str, datetime]] = []
        self.stops: list[tuple[str, str, int | None, int]] = []

    async def begin(self, started_at):
        return self.walk_id

    async def record_products(self, walk_id, products, seen_at):
        self.recorded.append(list(products))
        return len(products)

    async def complete(self, walk_id, completed_at, reported_total, distinct_products):
        self.completed.append((walk_id, completed_at, reported_total, distinct_products))

    async def mark_departures(self, walk_id, completed_at):
        self.departures.append((walk_id, completed_at))
        return len(self.departures)

    async def stop(self, walk_id, reason, reported_total, distinct_products):
        self.stops.append((walk_id, reason, reported_total, distinct_products))


class FakePsPlusRepository:
    def __init__(self, categories):
        self._categories = list(categories)
        self.writers: list[FakeWalkWriter] = []
        self.locked: list[str] = []

    async def list_categories(self):
        return list(self._categories)

    @asynccontextmanager
    async def walk(self, category_id):
        self.locked.append(category_id)
        writer = FakeWalkWriter()
        self.writers.append(writer)
        yield writer


class FakeCatalog:
    def __init__(self):
        self.admitted: list[list[StoreProduct]] = []

    async def backfill_store_products(self, products):
        self.admitted.append(list(products))
        return len(products), _NO_COVERS_CACHED


class FixedClock:
    def __init__(self):
        self.now = new_utc_instant()

    def __call__(self):
        self.now += timedelta.resolution
        return self.now


def _service(client, repository, catalog=None):
    return PsPlusWalkService(
        client, repository, catalog or FakeCatalog(), page_delay_seconds=NO_DELAY_SECONDS, clock=FixedClock()
    )


async def test_a_walk_interrupted_on_page_two_marks_no_departure():
    walked = category()
    products = [product()]
    pages = [page(products, total=len(products) + new_small_count())]
    client = FakeStoreClient(pages, raise_on_page=len(pages) + _FIRST_CALL)
    repository = FakePsPlusRepository([walked])

    progress = await _service(client, repository).walk_category(walked)

    writer = repository.writers[0]
    assert not progress.completed
    assert progress.stopped_reason == WalkStoppedReason.QUERY_ROTATED
    assert writer.departures == []
    assert writer.completed == []
    assert [reason for _, reason, _, _ in writer.stops] == [WalkStoppedReason.QUERY_ROTATED]


async def test_a_completed_walk_marks_departures_only_when_nothing_was_missed():
    walked = category()
    client = FakeStoreClient([page([product(), product()], is_last=True)])
    repository = FakePsPlusRepository([walked])

    progress = await _service(client, repository).walk_category(walked)

    writer = repository.writers[0]
    assert progress.completed
    assert progress.coverage_shortfall == _NO_SHORTFALL
    assert [walk_id for walk_id, _ in writer.departures] == [writer.walk_id]


async def test_a_completed_walk_with_a_coverage_shortfall_marks_no_departure():
    walked = category()
    shortfall = new_small_count()
    products = [product()]
    client = FakeStoreClient([page(products, is_last=True, total=len(products) + shortfall)])
    repository = FakePsPlusRepository([walked])

    progress = await _service(client, repository).walk_category(walked)

    assert progress.completed
    assert progress.coverage_shortfall == shortfall
    assert repository.writers[0].departures == []


async def test_a_category_whose_reporting_name_lost_its_prefix_stops_and_writes_nothing():
    walked = category(prefix=_PREFIX)
    client = FakeStoreClient([page([product()], is_last=True, reporting_name=new_reporting_name(_OTHER_PREFIX))])
    repository = FakePsPlusRepository([walked])

    progress = await _service(client, repository).walk_category(walked)

    writer = repository.writers[0]
    assert progress.stopped_reason == WalkStoppedReason.CATEGORY_RENAMED
    assert writer.recorded == []
    assert writer.departures == []


async def test_a_product_with_no_upsell_text_is_still_recorded():
    walked = category()
    member = product(raw={PRICE_KEY: {UPSELL_TEXT_KEY: None}})
    client = FakeStoreClient([page([member], is_last=True)])
    repository = FakePsPlusRepository([walked])

    await _service(client, repository).walk_category(walked)

    assert repository.writers[0].recorded == [[member]]


async def test_a_full_game_member_is_admitted_to_the_shared_catalog():
    walked = category()
    member = product()
    catalog = FakeCatalog()
    client = FakeStoreClient([page([member], is_last=True)])
    repository = FakePsPlusRepository([walked])

    await _service(client, repository, catalog).walk_category(walked)

    assert catalog.admitted == [[member]]


async def test_a_bundle_member_is_recorded_but_never_admitted():
    walked = category()
    bundle = StoreProduct(
        product_id=new_store_product_id(),
        name=new_game_title(),
        platforms=(ConsolePlatform.PS5,),
        np_title_id=new_ps4_title_id(),
        cover_image_url=None,
        classification=lowercase_token(),
    )
    catalog = FakeCatalog()
    client = FakeStoreClient([page([bundle], is_last=True)])
    repository = FakePsPlusRepository([walked])

    await _service(client, repository, catalog).walk_category(walked)

    assert repository.writers[0].recorded == [[bundle]]
    assert catalog.admitted == []


async def test_a_renamed_category_admits_nothing():
    walked = category(prefix=_PREFIX)
    catalog = FakeCatalog()
    client = FakeStoreClient([page([product()], is_last=True, reporting_name=new_reporting_name(_OTHER_PREFIX))])
    repository = FakePsPlusRepository([walked])

    await _service(client, repository, catalog).walk_category(walked)

    assert catalog.admitted == []


async def test_a_bundle_is_a_member_too():
    walked = category()
    bundle = StoreProduct(
        product_id=new_store_product_id(),
        name=new_game_title(),
        platforms=(ConsolePlatform.PS5,),
        np_title_id=new_ps4_title_id(),
        cover_image_url=None,
        classification=lowercase_token(),
    )
    client = FakeStoreClient([page([bundle], is_last=True)])
    repository = FakePsPlusRepository([walked])

    await _service(client, repository).walk_category(walked)

    assert repository.writers[0].recorded == [[bundle]]


async def test_the_walk_asks_for_no_facet_filter():
    walked = category()
    client = FakeStoreClient([page([product()], is_last=True)])

    await _service(client, FakePsPlusRepository([walked])).walk_category(walked)

    assert client.calls == [(walked.category_id, NO_OFFSET, PAGE_SIZE)]


async def test_an_empty_first_page_stops_as_no_products():
    walked = category()
    client = FakeStoreClient([page([], is_last=True)])
    repository = FakePsPlusRepository([walked])

    progress = await _service(client, repository).walk_category(walked)

    assert progress.stopped_reason == WalkStoppedReason.NO_PRODUCTS
    assert not progress.completed
    assert repository.writers[0].departures == []


async def test_a_page_budget_stops_short_and_marks_no_departure():
    walked = category()
    pages = [page([product()], total=new_positive_count()), page([product()], total=new_positive_count())]
    client = FakeStoreClient(pages)
    repository = FakePsPlusRepository([walked])

    progress = await _service(client, repository).walk_category(walked, max_pages=_SINGLE_PAGE)

    assert progress.stopped_reason == WalkStoppedReason.PAGE_BUDGET_EXHAUSTED
    assert progress.pages_read == _SINGLE_PAGE
    assert repository.writers[0].departures == []


async def test_walk_all_takes_each_category_under_its_own_lock():
    extra, premium = category(tier=_TIER), category(tier=_OTHER_TIER, prefix=_OTHER_PREFIX)
    client = FakeStoreClient([page([product()], is_last=True), page([product()], is_last=True, prefix=_OTHER_PREFIX)])
    repository = FakePsPlusRepository([extra, premium])

    results = await _service(client, repository).walk_all()

    assert [progress.tier for progress in results] == [_TIER, _OTHER_TIER]
    assert repository.locked == [extra.category_id, premium.category_id]


async def test_walk_all_stops_at_the_first_rotated_query():
    extra, premium = category(tier=_TIER), category(tier=_OTHER_TIER, prefix=_OTHER_PREFIX)
    client = FakeStoreClient([], raise_on_page=_FIRST_CALL)
    repository = FakePsPlusRepository([extra, premium])

    results = await _service(client, repository).walk_all()

    assert [progress.category_id for progress in results] == [extra.category_id]
