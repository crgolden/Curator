from __future__ import annotations

import asyncio
import contextlib
import logging
from collections.abc import Sequence
from typing import Any, Final, Protocol

from curator.telemetry import record_queue_depth

logger = logging.getLogger(__name__)

POLL_INTERVAL_SECONDS: Final = 900.0
POLL_FAILED_MESSAGE: Final = "Failed to poll Service Bus runtime properties for queue %s"
NO_COUNTS_MESSAGE: Final = "Service Bus queue %s reported no message counts; skipping this cycle"


class QueueRuntimeProperties(Protocol):
    @property
    def active_message_count(self) -> int | None: ...

    @property
    def dead_letter_message_count(self) -> int | None: ...


class QueueRuntimePropertiesReader(Protocol):
    def get_queue_runtime_properties(self, queue_name: str, **kwargs: Any) -> QueueRuntimeProperties: ...


class QueueDepthMonitor:
    def __init__(self, admin_client: QueueRuntimePropertiesReader, queue_names: Sequence[str]) -> None:
        self._admin_client = admin_client
        self._queue_names = queue_names
        self._task: asyncio.Task[None] | None = None

    @property
    def running(self) -> bool:
        return self._task is not None

    def start(self) -> None:
        self._task = asyncio.create_task(self._run())

    async def stop(self) -> None:
        if self._task is not None:
            self._task.cancel()
            with contextlib.suppress(asyncio.CancelledError):
                await self._task
            self._task = None

    async def _run(self) -> None:
        while True:
            await self.poll_once()
            await asyncio.sleep(POLL_INTERVAL_SECONDS)

    async def poll_once(self) -> None:
        for queue_name in self._queue_names:
            try:
                properties = await asyncio.to_thread(self._admin_client.get_queue_runtime_properties, queue_name)
            except Exception:
                logger.exception(POLL_FAILED_MESSAGE, queue_name)
                continue
            active_count, dead_letter_count = properties.active_message_count, properties.dead_letter_message_count
            if active_count is None or dead_letter_count is None:
                logger.warning(NO_COUNTS_MESSAGE, queue_name)
                continue
            record_queue_depth(queue_name, active_count, dead_letter_count)
