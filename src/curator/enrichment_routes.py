from __future__ import annotations

from datetime import UTC, datetime
from http import HTTPStatus
from typing import Annotated, Any, Final

from fastapi import APIRouter, Depends, HTTPException, Request
from pydantic import BaseModel

from curator.deps import require_admin
from curator.jobs.queue_publisher import QueuePublisher
from curator.jobs.repository import JOB_KIND_ENRICHMENT, JobRunsRepository
from curator.jobs.staleness import abandoned_run_reason
from curator.openapi_responses import (
    BEARER_ERROR_RESPONSES,
    NOT_FOUND_OR_CONFLICT_RESPONSES,
    NOT_FOUND_RESPONSES,
)
from curator.token_validation import TokenClaims

ENRICHMENT_TAG: Final = "enrichment"
ENRICHMENT_RUNS_PATH: Final = "/enrichment/runs"
ENRICHMENT_RUNS_LATEST_PATH: Final = ENRICHMENT_RUNS_PATH + "/latest"
ENRICHMENT_RUN_PATH: Final = ENRICHMENT_RUNS_PATH + "/{run_id}"
ENRICHMENT_RUN_CANCEL_PATH: Final = ENRICHMENT_RUN_PATH + "/cancel"

router = APIRouter(tags=[ENRICHMENT_TAG])

NO_ENRICHMENT_QUEUE_DETAIL: Final = "Enrichment queue is not configured."
ENRICHMENT_RUN_FINISHED_DETAIL: Final = "This enrichment run has already finished."
NO_ENRICHMENT_RUN_DETAIL: Final = "No enrichment run has been queued yet."


CANCELLED_BY_ADMIN = "An administrator cancelled this enrichment run before it finished."
ENRICHMENT_RUN_NOUN = "enrichment run"
ENRICHMENT_RUN_NOT_FOUND_DETAIL = "Enrichment run not found."


class EnrichmentRunResponse(BaseModel):
    run_id: str


class EnrichmentRunStatusResponse(BaseModel):
    run_id: str
    status: str
    error: str | None
    result_summary: dict[str, Any] | None


@router.post(ENRICHMENT_RUNS_PATH, status_code=HTTPStatus.ACCEPTED, responses=BEARER_ERROR_RESPONSES)
async def start_enrichment_run(
    request: Request, _claims: Annotated[TokenClaims, Depends(require_admin)]
) -> EnrichmentRunResponse:
    """Queue a global catalog re-enrichment job. Admin-scoped.

    :returns: The live in-flight run's id if one exists, otherwise a newly queued run's id -- an
        in-flight run that has gone stale (:data:`~curator.jobs.staleness.STALE_RUN_THRESHOLD`) is
        marked failed and superseded.
    :raises fastapi.HTTPException: 503, if the job queue isn't configured on this deployment.
    """
    job_runs_repository: JobRunsRepository = request.app.state.job_runs_repository
    active_run = await job_runs_repository.find_active_global_run(JOB_KIND_ENRICHMENT)
    if active_run is not None:
        reason = abandoned_run_reason(active_run, datetime.now(UTC), noun=ENRICHMENT_RUN_NOUN)
        if reason is None:
            return EnrichmentRunResponse(run_id=active_run.run_id)
        await job_runs_repository.mark_failed(active_run.run_id, reason)

    queue_publisher: QueuePublisher | None = request.app.state.queue_publisher
    if queue_publisher is None:
        raise HTTPException(status_code=HTTPStatus.SERVICE_UNAVAILABLE, detail=NO_ENRICHMENT_QUEUE_DETAIL)

    run_id = await queue_publisher.publish_enrichment_run()
    return EnrichmentRunResponse(run_id=run_id)


@router.post(ENRICHMENT_RUN_CANCEL_PATH, responses=NOT_FOUND_OR_CONFLICT_RESPONSES)
async def cancel_enrichment_run(
    request: Request, run_id: str, _claims: Annotated[TokenClaims, Depends(require_admin)]
) -> EnrichmentRunStatusResponse:
    """Stand a still-running enrichment run down, so a fresh one can be queued. Admin-scoped.

    Cancelling is a terminal ``job_runs.status``, not a row deletion -- see
    ``0046_job_runs_cancelled_status.sql``. Deploy order matters: the migration must be applied to the
    target database before any writer sends the value.

    :returns: The run as it now stands.
    :raises fastapi.HTTPException: 404, if ``run_id`` doesn't exist or isn't an enrichment run; 409, if it
        has already finished, failed or been cancelled.
    """
    job_runs_repository: JobRunsRepository = request.app.state.job_runs_repository
    run = await job_runs_repository.get(run_id)
    if run is None or run.kind != JOB_KIND_ENRICHMENT:
        raise HTTPException(status_code=HTTPStatus.NOT_FOUND, detail=ENRICHMENT_RUN_NOT_FOUND_DETAIL)

    if not await job_runs_repository.cancel(run_id, CANCELLED_BY_ADMIN):
        raise HTTPException(status_code=HTTPStatus.CONFLICT, detail=ENRICHMENT_RUN_FINISHED_DETAIL)

    cancelled = await job_runs_repository.get(run_id)
    if cancelled is None:
        raise HTTPException(status_code=HTTPStatus.NOT_FOUND, detail=ENRICHMENT_RUN_NOT_FOUND_DETAIL)
    return EnrichmentRunStatusResponse(
        run_id=cancelled.run_id,
        status=cancelled.status,
        error=cancelled.error,
        result_summary=cancelled.result_summary,
    )


@router.get(ENRICHMENT_RUNS_LATEST_PATH, responses=NOT_FOUND_RESPONSES)
async def get_latest_enrichment_run(
    request: Request, _claims: Annotated[TokenClaims, Depends(require_admin)]
) -> EnrichmentRunStatusResponse:
    """Return the most recently queued enrichment run's status. Admin-scoped.

    Declared before ``GET /enrichment/runs/{run_id}`` -- FastAPI matches routes in registration order, so
    a ``run_id={run_id}`` route declared first would capture ``/runs/latest`` as ``run_id="latest"``.

    :returns: The latest run's status.
    :raises fastapi.HTTPException: 404, if no enrichment run has ever been queued.
    """
    job_runs_repository: JobRunsRepository = request.app.state.job_runs_repository
    run = await job_runs_repository.get_latest_by_kind(JOB_KIND_ENRICHMENT)
    if run is None:
        raise HTTPException(status_code=HTTPStatus.NOT_FOUND, detail=NO_ENRICHMENT_RUN_DETAIL)
    return EnrichmentRunStatusResponse(
        run_id=run.run_id, status=run.status, error=run.error, result_summary=run.result_summary
    )


@router.get(ENRICHMENT_RUN_PATH, responses=NOT_FOUND_RESPONSES)
async def get_enrichment_run_status(
    request: Request, run_id: str, _claims: Annotated[TokenClaims, Depends(require_admin)]
) -> EnrichmentRunStatusResponse:
    """Poll one previously queued enrichment run's status. Admin-scoped.

    Unlike ``GET /library/refresh/{run_id}``, not ownership-checked against the caller's own ``sub`` --
    enrichment runs are global (``identity_sub`` is always ``None``), so any admin may poll any run.

    :returns: The run's current status.
    :raises fastapi.HTTPException: 404, if ``run_id`` doesn't exist or isn't an enrichment run.
    """
    job_runs_repository: JobRunsRepository = request.app.state.job_runs_repository
    run = await job_runs_repository.get(run_id)
    if run is None or run.kind != JOB_KIND_ENRICHMENT:
        raise HTTPException(status_code=HTTPStatus.NOT_FOUND, detail=ENRICHMENT_RUN_NOT_FOUND_DETAIL)
    return EnrichmentRunStatusResponse(
        run_id=run.run_id, status=run.status, error=run.error, result_summary=run.result_summary
    )
