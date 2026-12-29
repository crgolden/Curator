from __future__ import annotations

import asyncio
import threading
from typing import NamedTuple

import pytest

from curator import telemetry
from curator.jobs.queue_depth_monitor import QueueDepthMonitor
from curator.testing.generated import lowercase_token, new_positive_count


class _Depth(NamedTuple):
    active_message_count: int | None
    dead_letter_message_count: int | None


def _new_depth() -> _Depth:
    return _Depth(new_positive_count(), new_positive_count())


class _FakeAdminClient:
    def __init__(self, depth_by_queue: dict[str, _Depth]) -> None:
        self._depth_by_queue = depth_by_queue
        self.calls: list[str] = []
        self.polled = threading.Event()

    def get_queue_runtime_properties(self, queue_name: str, **_options: object) -> _Depth:
        self.calls.append(queue_name)
        self.polled.set()
        return self._depth_by_queue[queue_name]


@pytest.fixture(autouse=True)
def _clear_queue_depth_gauges():
    telemetry._QUEUE_ACTIVE_COUNTS.clear()
    telemetry._QUEUE_DEAD_LETTER_COUNTS.clear()
    yield
    telemetry._QUEUE_ACTIVE_COUNTS.clear()
    telemetry._QUEUE_DEAD_LETTER_COUNTS.clear()


async def test_poll_once_records_active_and_dead_letter_counts_per_queue():
    first_queue, second_queue = lowercase_token(), lowercase_token()
    first, second = _new_depth(), _new_depth()
    admin_client = _FakeAdminClient({first_queue: first, second_queue: second})
    monitor = QueueDepthMonitor(admin_client, [first_queue, second_queue])

    await monitor.poll_once()

    active = dict(telemetry._QUEUE_ACTIVE_COUNTS)
    dead_letter = dict(telemetry._QUEUE_DEAD_LETTER_COUNTS)
    assert active == {first_queue: first.active_message_count, second_queue: second.active_message_count}
    assert dead_letter == {
        first_queue: first.dead_letter_message_count,
        second_queue: second.dead_letter_message_count,
    }


async def test_poll_once_continues_past_a_queue_the_admin_client_refuses():
    refused_queue, answering_queue = lowercase_token(), lowercase_token()
    answered = _new_depth()
    admin_client = _FakeAdminClient({answering_queue: answered})
    monitor = QueueDepthMonitor(admin_client, [refused_queue, answering_queue])

    await monitor.poll_once()

    assert admin_client.calls == [refused_queue, answering_queue]
    active = dict(telemetry._QUEUE_ACTIVE_COUNTS)
    assert active == {answering_queue: answered.active_message_count}


async def test_poll_once_skips_a_queue_reporting_no_counts():
    queue = lowercase_token()
    monitor = QueueDepthMonitor(_FakeAdminClient({queue: _Depth(None, None)}), [queue])

    await monitor.poll_once()

    assert telemetry._QUEUE_ACTIVE_COUNTS == {}
    assert telemetry._QUEUE_DEAD_LETTER_COUNTS == {}


async def test_start_polls_in_the_background_until_stopped():
    queue = lowercase_token()
    admin_client = _FakeAdminClient({queue: _new_depth()})
    monitor = QueueDepthMonitor(admin_client, [queue])

    monitor.start()
    started = monitor.running
    await asyncio.to_thread(admin_client.polled.wait)
    await monitor.stop()

    assert (started, monitor.running) == (True, False)
