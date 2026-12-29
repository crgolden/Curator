from __future__ import annotations

from datetime import datetime
from http import HTTPStatus
from typing import Annotated, Final

from fastapi import APIRouter, Depends, HTTPException, Request, Response
from pydantic import BaseModel

from curator.deps import PREFERENCE_NOT_LINKED_DETAIL, require_bearer
from curator.jobs.queue_publisher import QueuePublisher
from curator.openapi_responses import (
    BEARER_ERROR_RESPONSES,
    NOT_FOUND_RESPONSES,
)
from curator.persistence.refresh_schedules_repository import (
    Cadence,
    RefreshSchedule,
    RefreshSchedulesRepository,
    next_run_after,
)
from curator.persistence.repository import Repository
from curator.token_validation import TokenClaims

REFRESH_SCHEDULE_TAG: Final = "refresh-schedule"
REFRESH_SCHEDULE_PATH: Final = "/me/refresh-schedule"

router = APIRouter(tags=[REFRESH_SCHEDULE_TAG])

NO_SCHEDULE_DETAIL: Final = "No refresh schedule configured."
NO_QUEUE_DETAIL: Final = "Scheduled refreshes are not configured."


class RefreshScheduleRequest(BaseModel):
    cadence: Cadence
    ps_plus_watch: bool = False


class RefreshScheduleResponse(BaseModel):
    cadence: Cadence
    ps_plus_watch: bool
    next_run_at: datetime
    last_run_at: datetime | None
    consecutive_failures: int
    paused_reason: str | None


@router.get(REFRESH_SCHEDULE_PATH, responses=NOT_FOUND_RESPONSES)
async def get_refresh_schedule(
    request: Request, claims: Annotated[TokenClaims, Depends(require_bearer)]
) -> RefreshScheduleResponse:
    """Return the caller's recurring-refresh schedule.

    :raises fastapi.HTTPException: 404, if the caller has no PSN link or no schedule.
    """
    await _require_link(request, claims.sub)
    repository: RefreshSchedulesRepository = request.app.state.refresh_schedules_repository
    schedule = await repository.get(claims.sub)
    if schedule is None:
        raise HTTPException(status_code=HTTPStatus.NOT_FOUND, detail=NO_SCHEDULE_DETAIL)
    return _response(schedule)


@router.put(REFRESH_SCHEDULE_PATH, responses=NOT_FOUND_RESPONSES)
async def set_refresh_schedule(
    body: RefreshScheduleRequest,
    request: Request,
    claims: Annotated[TokenClaims, Depends(require_bearer)],
) -> RefreshScheduleResponse:
    """Create or replace the caller's schedule and publish its first run.

    A healthy schedule saved again with the same cadence keeps its ``next_run_at`` and the message already
    scheduled for it; only a new cadence, a paused chain or a first opt-in starts the clock from now.

    :raises fastapi.HTTPException: 404, if the caller has no PSN link; 503, if no scheduled-refresh queue
        is configured, since a stored schedule nothing will ever act on is worse than a refused one.
    """
    await _require_link(request, claims.sub)
    queue_publisher: QueuePublisher | None = request.app.state.queue_publisher
    if queue_publisher is None:
        raise HTTPException(status_code=HTTPStatus.SERVICE_UNAVAILABLE, detail=NO_QUEUE_DETAIL)

    repository: RefreshSchedulesRepository = request.app.state.refresh_schedules_repository
    current = await repository.get(claims.sub)
    if current is not None and current.paused_reason is None and current.cadence == body.cadence:
        schedule = await repository.upsert(
            claims.sub, cadence=body.cadence, ps_plus_watch=body.ps_plus_watch, next_run_at=current.next_run_at
        )
        return _response(schedule)

    next_run_at = next_run_after(body.cadence)
    schedule = await repository.upsert(
        claims.sub, cadence=body.cadence, ps_plus_watch=body.ps_plus_watch, next_run_at=next_run_at
    )
    await queue_publisher.publish_scheduled_library_refresh(claims.sub, next_run_at)
    return _response(schedule)


@router.delete(REFRESH_SCHEDULE_PATH, status_code=HTTPStatus.NO_CONTENT, responses=BEARER_ERROR_RESPONSES)
async def delete_refresh_schedule(
    request: Request, claims: Annotated[TokenClaims, Depends(require_bearer)]
) -> Response:
    """Remove the caller's schedule, withdrawing the opt-in.

    Any message already scheduled is left to fire and be discarded by the processor, which finds no row to
    act on -- Service Bus cannot recall a scheduled message this app no longer holds the sequence number
    for, and the absent row is already the authoritative answer.
    """
    repository: RefreshSchedulesRepository = request.app.state.refresh_schedules_repository
    await repository.delete(claims.sub)
    return Response(status_code=HTTPStatus.NO_CONTENT)


async def _require_link(request: Request, sub: str) -> None:
    repository: Repository = request.app.state.repository
    if await repository.get_link(sub) is None:
        raise HTTPException(status_code=HTTPStatus.NOT_FOUND, detail=PREFERENCE_NOT_LINKED_DETAIL)


def _response(schedule: RefreshSchedule) -> RefreshScheduleResponse:
    return RefreshScheduleResponse(
        cadence=schedule.cadence,
        ps_plus_watch=schedule.ps_plus_watch,
        next_run_at=schedule.next_run_at,
        last_run_at=schedule.last_run_at,
        consecutive_failures=schedule.consecutive_failures,
        paused_reason=schedule.paused_reason,
    )
