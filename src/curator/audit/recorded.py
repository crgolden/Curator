from __future__ import annotations

from collections.abc import AsyncIterator
from contextlib import asynccontextmanager
from dataclasses import dataclass
from typing import Protocol

from starlette.requests import Request

from curator.audit.repository import OUTCOME_COMPLETED, OUTCOME_FAILED


class ActionRecorder(Protocol):
    async def begin(self, identity_sub: str, action: str, detail: str | None = None) -> str: ...

    async def finish(self, log_id: str, outcome: str, detail: str | None = None) -> None: ...


def request_recorder(request: Request) -> ActionRecorder:
    recorder: ActionRecorder = request.app.state.audit_repository
    return recorder


@dataclass(slots=True)
class RecordedAction:
    log_id: str
    detail: str | None = None
    outcome: str = OUTCOME_COMPLETED


@asynccontextmanager
async def recorded(
    recorder: ActionRecorder, identity_sub: str, action: str, detail: str | None = None
) -> AsyncIterator[RecordedAction]:
    entry = RecordedAction(await recorder.begin(identity_sub, action, detail))
    body_returned = False
    try:
        yield entry
        body_returned = True
    except Exception:
        await recorder.finish(entry.log_id, OUTCOME_FAILED, entry.detail)
        raise
    finally:
        if body_returned:
            await recorder.finish(entry.log_id, entry.outcome, entry.detail)
