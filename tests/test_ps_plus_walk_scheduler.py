from __future__ import annotations

from curator.jobs.ps_plus_walk_scheduler import (
    DEFAULT_MAX_PAGES_PER_CATEGORY,
    DEFAULT_WALK_INTERVAL,
    SCHEDULED_WALK_FAILED_MESSAGE,
    PsPlusWalkScheduler,
)
from curator.testing.generated import lowercase_token, new_positive_count, new_short_interval, new_utc_instant


class FakeWalker:
    def __init__(self, *, fails=False):
        self.page_budgets = []
        self._fails = fails

    async def walk_all(self, *, max_pages_per_category=None):
        self.page_budgets.append(max_pages_per_category)
        if self._fails:
            raise RuntimeError(lowercase_token())
        return []


class FakeHistory:
    def __init__(self, latest):
        self._latest = latest

    async def latest_walk_started_at(self):
        return self._latest


_NOW = new_utc_instant()


def _scheduler(walker, latest, **options):
    return PsPlusWalkScheduler(walker, FakeHistory(latest), clock=lambda: _NOW, **options)


async def test_walks_when_no_walk_has_ever_run():
    walker = FakeWalker()

    ran = await _scheduler(walker, None).check_once()

    assert ran
    assert walker.page_budgets == [DEFAULT_MAX_PAGES_PER_CATEGORY]


async def test_does_not_walk_when_the_last_walk_is_younger_than_the_interval():
    walker = FakeWalker()

    ran = await _scheduler(walker, _NOW - DEFAULT_WALK_INTERVAL + new_short_interval()).check_once()

    assert not ran
    assert walker.page_budgets == []


async def test_walks_when_the_last_walk_is_at_least_the_interval_old():
    walker = FakeWalker()

    ran = await _scheduler(walker, _NOW - DEFAULT_WALK_INTERVAL).check_once()

    assert ran
    assert walker.page_budgets == [DEFAULT_MAX_PAGES_PER_CATEGORY]


async def test_a_scheduled_walk_is_bounded_by_the_default_page_budget():
    walker = FakeWalker()

    await _scheduler(walker, None).check_once()

    assert walker.page_budgets == [DEFAULT_MAX_PAGES_PER_CATEGORY]


async def test_a_configured_page_budget_reaches_the_walk():
    walker = FakeWalker()
    page_budget = new_positive_count()

    await _scheduler(walker, None, max_pages_per_category=page_budget).check_once()

    assert walker.page_budgets == [page_budget]


async def test_a_failed_walk_is_logged_and_does_not_escape_the_loop(caplog):
    walker = FakeWalker(fails=True)

    ran = await _scheduler(walker, None).check_once()

    assert not ran
    assert walker.page_budgets == [DEFAULT_MAX_PAGES_PER_CATEGORY]
    assert [record.getMessage() for record in caplog.records] == [SCHEDULED_WALK_FAILED_MESSAGE]


async def test_stop_before_start_is_a_no_op():
    await _scheduler(FakeWalker(), None).stop()
