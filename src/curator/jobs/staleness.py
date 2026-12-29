from __future__ import annotations

from datetime import datetime, timedelta
from typing import Final

from curator.jobs.repository import JOB_STATUS_RUNNING, JobRun

STALE_RUN_THRESHOLD: Final = timedelta(hours=24)
LEASE_LAPSED_MESSAGE: Final = "This {noun} stopped before it finished, so a new one has been started in its place."
NO_PROGRESS_MESSAGE: Final = (
    "This {noun} made no progress for over 24 hours, so a new one has been started in its place."
)


def lease_lapsed_reason(noun: str) -> str:
    return LEASE_LAPSED_MESSAGE.format(noun=noun)


def no_progress_reason(noun: str) -> str:
    return NO_PROGRESS_MESSAGE.format(noun=noun)


def abandoned_run_reason(run: JobRun, now: datetime, *, noun: str) -> str | None:
    if run.status == JOB_STATUS_RUNNING:
        if run.lease_expires_at is not None and run.lease_expires_at > now:
            return None
        return lease_lapsed_reason(noun)
    if now - run.updated_at < STALE_RUN_THRESHOLD:
        return None
    return no_progress_reason(noun)
