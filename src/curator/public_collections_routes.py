from __future__ import annotations

from http import HTTPStatus
from typing import Final

from fastapi import APIRouter, HTTPException, Request
from pydantic import BaseModel

from curator.collections.repository import CollectionItem, CollectionsRepository
from curator.openapi_responses import NOT_FOUND_RESPONSE, OpenApiResponses

PUBLIC_COLLECTIONS_TAG: Final = "public-collections"
PUBLIC_COLLECTIONS_SHARE_PATH: Final = "/public/collections/{share_slug}"

router = APIRouter(tags=[PUBLIC_COLLECTIONS_TAG])

SHARED_COLLECTION_RESPONSES: Final[OpenApiResponses] = {HTTPStatus.NOT_FOUND: NOT_FOUND_RESPONSE}
COLLECTION_NOT_FOUND_DETAIL: Final = "Collection not found."


class CollectionItemResponse(BaseModel):
    game_id: str
    rank: int
    title: str
    franchise: str | None
    genre: str | None
    aaa_tier: str | None
    critical_score: float | None
    oc_score: float | None
    psn_rating: float | None
    cover_image_url: str | None
    owner_has_access: bool


def _to_item_response(item: CollectionItem) -> CollectionItemResponse:
    return CollectionItemResponse(
        game_id=item.game_id,
        rank=item.rank,
        title=item.title,
        franchise=item.franchise,
        genre=item.genre,
        aaa_tier=item.aaa_tier,
        critical_score=item.critical_score,
        oc_score=item.oc_score,
        psn_rating=item.psn_rating,
        cover_image_url=item.cover_image_url,
        owner_has_access=item.owner_has_access,
    )


class PublicCollectionResponse(BaseModel):
    definition_id: str
    name: str
    description: str | None
    visibility: str
    items: list[CollectionItemResponse]


@router.get(PUBLIC_COLLECTIONS_SHARE_PATH, responses=SHARED_COLLECTION_RESPONSES)
async def get_public_collection(request: Request, share_slug: str) -> PublicCollectionResponse:
    """Return a shared collection by its public link -- no ``Authorization`` header, no caller identity.

    :raises fastapi.HTTPException: 404, if ``share_slug`` is unknown or names a currently-``"private"``
        collection (the two are indistinguishable here by design -- see the module docstring).
    """
    collections_repository: CollectionsRepository = request.app.state.collections_repository
    definition = await collections_repository.get_definition_by_share_slug(share_slug)
    if definition is None:
        raise HTTPException(status_code=HTTPStatus.NOT_FOUND, detail=COLLECTION_NOT_FOUND_DETAIL)

    items = await collections_repository.list_definition_items(definition.definition_id)
    return PublicCollectionResponse(
        definition_id=definition.definition_id,
        name=definition.name,
        description=definition.description,
        visibility=definition.visibility,
        items=[_to_item_response(item) for item in items],
    )
