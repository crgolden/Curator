from __future__ import annotations

from datetime import datetime
from http import HTTPStatus
from typing import Annotated, Final

from fastapi import APIRouter, Depends, HTTPException, Request
from pydantic import BaseModel

from curator.catalog.ps_plus_repository import PsPlusRepository, PsPlusTier, PsPlusTitle
from curator.deps import PREFERENCE_NOT_LINKED_DETAIL, require_bearer
from curator.openapi_responses import NOT_FOUND_RESPONSES
from curator.persistence.repository import Repository
from curator.token_validation import TokenClaims

PS_PLUS_TAG: Final = "ps-plus"
ME_PS_PLUS_ROTATION_PATH: Final = "/me/ps-plus-rotation"
ME_PS_PLUS_ROTATION_SUMMARY_PATH: Final = ME_PS_PLUS_ROTATION_PATH + "/summary"

router = APIRouter(tags=[PS_PLUS_TAG])


class PsPlusTitleResponse(BaseModel):
    title_id: str
    game_id: str | None
    title: str | None
    tier: PsPlusTier | None
    platforms: list[str]
    cover_image_url: str | None
    store_product_id: str | None
    since_at: datetime | None


class PsPlusCategoryResponse(BaseModel):
    tier: PsPlusTier
    walked_at: datetime | None
    total: int


class PsPlusRotationResponse(BaseModel):
    catalog_walked_at: datetime | None
    since: datetime | None
    added: list[PsPlusTitleResponse]
    leaving: list[PsPlusTitleResponse]
    unclaimed: list[PsPlusTitleResponse]
    lapsed: list[PsPlusTitleResponse]
    categories: list[PsPlusCategoryResponse]


class PsPlusRotationSummaryResponse(BaseModel):
    catalog_walked_at: datetime | None
    unclaimed: int
    leaving: int


@router.get(ME_PS_PLUS_ROTATION_PATH, responses=NOT_FOUND_RESPONSES)
async def get_ps_plus_rotation(
    request: Request, claims: Annotated[TokenClaims, Depends(require_bearer)]
) -> PsPlusRotationResponse:
    """Report the PS Plus Game Catalog and Classics Catalog against the caller's own library.

    :raises fastapi.HTTPException: 404, if the caller has no PSN link.
    """
    await _require_link(request, claims.sub)
    repository: PsPlusRepository = request.app.state.ps_plus_repository
    report = await repository.rotation_report(claims.sub)
    return PsPlusRotationResponse(
        catalog_walked_at=report.catalog_walked_at,
        since=report.since,
        added=[_title(title) for title in report.added],
        leaving=[_title(title) for title in report.leaving],
        unclaimed=[_title(title) for title in report.unclaimed],
        lapsed=[_title(title) for title in report.lapsed],
        categories=[
            PsPlusCategoryResponse(tier=state.tier, walked_at=state.walked_at, total=state.total)
            for state in report.categories
        ],
    )


@router.get(ME_PS_PLUS_ROTATION_SUMMARY_PATH, responses=NOT_FOUND_RESPONSES)
async def get_ps_plus_rotation_summary(
    request: Request, claims: Annotated[TokenClaims, Depends(require_bearer)]
) -> PsPlusRotationSummaryResponse:
    """Count the caller's unclaimed and leaving PS Plus titles.

    :raises fastapi.HTTPException: 404, if the caller has no PSN link.
    """
    await _require_link(request, claims.sub)
    repository: PsPlusRepository = request.app.state.ps_plus_repository
    summary = await repository.rotation_summary(claims.sub)
    return PsPlusRotationSummaryResponse(
        catalog_walked_at=summary.catalog_walked_at, unclaimed=summary.unclaimed, leaving=summary.leaving
    )


async def _require_link(request: Request, sub: str) -> None:
    repository: Repository = request.app.state.repository
    if await repository.get_link(sub) is None:
        raise HTTPException(status_code=HTTPStatus.NOT_FOUND, detail=PREFERENCE_NOT_LINKED_DETAIL)


def _title(title: PsPlusTitle) -> PsPlusTitleResponse:
    return PsPlusTitleResponse(
        title_id=title.title_id,
        game_id=title.game_id,
        title=title.title,
        tier=title.tier,
        platforms=list(title.platforms),
        cover_image_url=title.cover_image_url,
        store_product_id=title.store_product_id,
        since_at=title.since_at,
    )
