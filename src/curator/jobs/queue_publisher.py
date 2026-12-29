from __future__ import annotations

import json
import uuid
from datetime import datetime
from typing import Any, Final, Protocol

from azure.servicebus import ServiceBusMessage
from opentelemetry.propagate import inject

from curator.jobs.repository import JOB_KIND_ENRICHMENT, JOB_KIND_LIBRARY_REFRESH, JobRunsRepository

_DIAGNOSTIC_ID_PROPERTY: Final = "Diagnostic-Id"
_TRACE_PARENT_KEY: Final = "traceparent"

RUN_ID_FIELD: Final = "run_id"
IDENTITY_SUB_FIELD: Final = "identity_sub"
SCHEDULED_FOR_FIELD: Final = "scheduled_for"
NO_SCHEDULED_QUEUE_MESSAGE: Final = "No scheduled-refresh queue is configured."


def _message_carrying_trace_context(body: str) -> ServiceBusMessage:
    carrier: dict[str, str] = {}
    inject(carrier)
    trace_parent = carrier.get(_TRACE_PARENT_KEY)

    if trace_parent is None:
        return ServiceBusMessage(body)

    properties: dict[str | bytes, int | float | bytes | str | uuid.UUID] = {_DIAGNOSTIC_ID_PROPERTY: trace_parent}
    properties.update(carrier)
    return ServiceBusMessage(body, application_properties=properties)


class MessageSender(Protocol):
    async def send_messages(self, message: Any) -> None: ...

    async def schedule_messages(self, messages: Any, schedule_time_utc: datetime) -> list[int]: ...


class QueuePublisher:
    def __init__(
        self,
        *,
        library_refresh_sender: MessageSender,
        enrichment_sender: MessageSender,
        job_runs_repository: JobRunsRepository,
        scheduled_refresh_sender: MessageSender | None = None,
    ) -> None:
        self._library_refresh_sender = library_refresh_sender
        self._enrichment_sender = enrichment_sender
        self._scheduled_refresh_sender = scheduled_refresh_sender
        self._job_runs_repository = job_runs_repository

    async def publish_library_refresh(self, identity_sub: str) -> str:
        run_id = str(uuid.uuid4())
        await self._job_runs_repository.create(run_id, JOB_KIND_LIBRARY_REFRESH, identity_sub)
        body = json.dumps({RUN_ID_FIELD: run_id, IDENTITY_SUB_FIELD: identity_sub})
        await self._library_refresh_sender.send_messages(_message_carrying_trace_context(body))
        return run_id

    async def publish_scheduled_library_refresh(self, identity_sub: str, scheduled_for: datetime) -> None:
        if self._scheduled_refresh_sender is None:
            raise RuntimeError(NO_SCHEDULED_QUEUE_MESSAGE)
        body = json.dumps({IDENTITY_SUB_FIELD: identity_sub, SCHEDULED_FOR_FIELD: scheduled_for.isoformat()})
        await self._scheduled_refresh_sender.schedule_messages(ServiceBusMessage(body), scheduled_for)

    async def publish_enrichment_run(self) -> str:
        run_id = str(uuid.uuid4())
        await self._job_runs_repository.create(run_id, JOB_KIND_ENRICHMENT)
        body = json.dumps({RUN_ID_FIELD: run_id})
        await self._enrichment_sender.send_messages(_message_carrying_trace_context(body))
        return run_id
