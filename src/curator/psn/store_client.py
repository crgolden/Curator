from __future__ import annotations

import logging
from collections.abc import Mapping, Sequence
from dataclasses import dataclass, field
from decimal import Decimal, InvalidOperation
from http import HTTPStatus
from typing import Any, Final

import httpx

from curator.logger_name import CURATOR_LOGGER_NAME
from curator.psn._graphql import DATA_KEY, ERRORS_KEY, MESSAGE_KEY, UNKNOWN_ERROR_DETAIL, persisted_query_params
from curator.psn._media import cover_image_url
from curator.psn._product_node import (
    BASE_PRICE_KEY,
    CLASSIFICATION_KEY,
    DISCOUNT_TEXT_KEY,
    DISCOUNTED_PRICE_KEY,
    ID_KEY,
    IS_FREE_KEY,
    IS_TIED_TO_SUBSCRIPTION_KEY,
    MEDIA_KEY,
    NAME_KEY,
    NP_TITLE_ID_KEY,
    PLATFORMS_KEY,
    PRICE_KEY,
)
from curator.query_params import NO_OFFSET

logger = logging.getLogger(CURATOR_LOGGER_NAME)

DEFAULT_PAGE_SIZE: Final = 100
CENSUS_PAGE_SIZE: Final = 1
DEFAULT_LOCALE: Final = "en-US"
LOGGED_HASH_LENGTH: Final = 12
FILTER_SEPARATOR: Final = ":"

HASH_REJECTED_MESSAGE: Final = "Store persisted-query hash %s rejected; trying the next candidate"
NO_HASH_MESSAGE: Final = "No persisted-query hash is configured for categoryGridRetrieve."
SERVER_ERROR_MESSAGE: Final = "PlayStation Store returned {status_code}."
FILTER_VALUE_MISSING_MESSAGE: Final = (
    "PlayStation Store cannot honor filter '{filter_expression}' on category {category_id}: "
    "that category publishes no '{facet_key}' value for facet '{facet_name}' (it offers "
    "{offered}). Filtering on it returns nothing, which would otherwise end the walk "
    "immediately and look like success."
)
FILTER_IGNORED_MESSAGE: Final = (
    "PlayStation Store ignored filter '{filter_expression}' on category {category_id}: the "
    "category reports {expected} products for that facet but the filtered query returned "
    "{total_count}. The gateway answers 200 for a filter it does not honor, so this is "
    "checked rather than trusted."
)
HASH_NOT_WHITELISTED_MESSAGE: Final = (
    "The persisted-query hash for '{operation_name}' is no longer whitelisted by the PlayStation "
    "Store; refresh it from the store site's own network traffic and update this client. "
    "Gateway said: {detail}"
)
HASH_NOT_FOUND_MESSAGE: Final = (
    "The PlayStation Store no longer knows the persisted-query hash for '{operation_name}'; refresh "
    "it from the store site's own network traffic. Gateway said: {detail}"
)
OPERATION_FAILED_MESSAGE: Final = "PlayStation Store '{operation_name}' failed: {detail}"

CATEGORY_GRID_RETRIEVE_OPERATION: Final = "categoryGridRetrieve"

PAGE_ARGS_VARIABLE: Final = "pageArgs"
SORT_BY_VARIABLE: Final = "sortBy"
FILTER_BY_VARIABLE: Final = "filterBy"
SIZE_KEY: Final = "size"
OFFSET_KEY: Final = "offset"

SORT_FIELD_KEY: Final = "name"
IS_ASCENDING_KEY: Final = "isAscending"
PRODUCT_RELEASE_DATE_SORT_FIELD: Final = "productReleaseDate"

INSERTION_IMMUNE_SORT: Final = {SORT_FIELD_KEY: PRODUCT_RELEASE_DATE_SORT_FIELD, IS_ASCENDING_KEY: True}

LOCALE_OVERRIDE_HEADER: Final = "x-psn-store-locale-override"
APOLLO_REQUIRE_PREFLIGHT_HEADER: Final = "apollo-require-preflight"
APOLLO_REQUIRE_PREFLIGHT_VALUE: Final = "true"
APOLLO_OPERATION_NAME_HEADER: Final = "x-apollo-operation-name"

PAGE_INFO_KEY: Final = "pageInfo"
TOTAL_COUNT_KEY: Final = "totalCount"
IS_LAST_KEY: Final = "isLast"
PRODUCTS_KEY: Final = "products"
REPORTING_NAME_KEY: Final = "reportingName"
FACET_OPTIONS_KEY: Final = "facetOptions"
FACET_NAME_KEY: Final = "name"
FACET_VALUES_KEY: Final = "values"
FACET_VALUE_KEY_KEY: Final = "key"
FACET_VALUE_COUNT_KEY: Final = "count"

NOT_WHITELISTED_MARKER: Final = "not whitelisted"

EXTENSIONS_KEY: Final = "extensions"
CODE_KEY: Final = "code"
PERSISTED_QUERY_NOT_FOUND_CODE: Final = "PERSISTED_QUERY_NOT_FOUND"
PERSISTED_QUERY_NOT_FOUND_MESSAGE: Final = "PersistedQueryNotFound"

CLASSIFICATION_FACET: Final = "storeDisplayClassification"

PRODUCT_GENRES_FACET: Final = "productGenres"

PS4_GAMES_CATEGORY_ID: Final = "44d8bb20-653e-431e-8ad0-c0a365f68d2f"

FULL_GAME_FACET_KEY: Final = "FULL_GAME"

FULL_GAME_FILTER: Final = f"{CLASSIFICATION_FACET}{FILTER_SEPARATOR}{FULL_GAME_FACET_KEY}"


class StoreCatalogError(Exception): ...


class StoreQueryRotatedError(StoreCatalogError): ...


class StoreFilterIgnoredError(StoreCatalogError): ...


FULL_GAME_CLASSIFICATION: Final = "Full Game"

_CENTS_PER_UNIT: Final = Decimal(100)


def parse_price_cents(display_price: Any) -> int | None:
    if not isinstance(display_price, str):
        return None
    digits = display_price.strip().lstrip("$").replace(",", "")
    if not digits or not digits[0].isdigit():
        return None
    try:
        amount = Decimal(digits)
    except InvalidOperation:
        return None
    return int((amount * _CENTS_PER_UNIT).to_integral_value())


@dataclass(frozen=True, slots=True)
class StorePrice:
    is_free: bool | None
    tied_to_subscription: bool | None
    base_cents: int | None
    discounted_cents: int | None
    discount_text: str | None


@dataclass(frozen=True, slots=True)
class StoreProduct:
    product_id: str
    name: str | None
    platforms: tuple[str, ...]
    np_title_id: str | None
    cover_image_url: str | None
    classification: str | None
    raw: Mapping[str, Any] = field(default_factory=dict)
    price: StorePrice | None = None

    @property
    def is_full_game(self) -> bool:
        return self.classification == FULL_GAME_CLASSIFICATION


@dataclass(frozen=True, slots=True)
class StoreCategoryPage:
    products: tuple[StoreProduct, ...]
    total_count: int
    offset: int
    is_last: bool
    reporting_name: str | None = None


class StoreCatalogClient:
    def __init__(
        self,
        client: httpx.AsyncClient,
        *,
        endpoint: str,
        query_hashes: Sequence[str],
        locale: str = DEFAULT_LOCALE,
    ) -> None:
        self._client = client
        self._endpoint = endpoint
        self._query_hashes = tuple(query_hashes)
        self._locale = locale

    async def category_page(
        self, category_id: str, *, offset: int = NO_OFFSET, size: int = DEFAULT_PAGE_SIZE, filter_by: Sequence[str] = ()
    ) -> StoreCategoryPage:
        grid = await self._retrieve_grid(category_id, offset=offset, size=size, filter_by=tuple(filter_by))
        page_info = grid.get(PAGE_INFO_KEY) or {}
        total_count = int(page_info.get(TOTAL_COUNT_KEY) or 0)
        _raise_for_ignored_filters(grid, tuple(filter_by), total_count, category_id)
        reporting_name = grid.get(REPORTING_NAME_KEY)
        return StoreCategoryPage(
            products=tuple(_to_product(raw) for raw in (grid.get(PRODUCTS_KEY) or []) if raw.get(ID_KEY)),
            total_count=total_count,
            offset=int(page_info.get(OFFSET_KEY, offset)),
            is_last=bool(page_info.get(IS_LAST_KEY)),
            reporting_name=reporting_name if isinstance(reporting_name, str) else None,
        )

    async def facet_census(self, category_id: str, facet_name: str) -> dict[str, int] | None:
        grid = await self._retrieve_grid(category_id, offset=NO_OFFSET, size=CENSUS_PAGE_SIZE, filter_by=())
        return _facet_census(grid, facet_name)

    async def _retrieve_grid(
        self, category_id: str, *, offset: int, size: int, filter_by: tuple[str, ...]
    ) -> dict[str, Any]:
        rotated: StoreQueryRotatedError | None = None
        for sha256_hash in self._query_hashes:
            try:
                return await self._request_grid(
                    category_id, offset=offset, size=size, sha256_hash=sha256_hash, filter_by=filter_by
                )
            except StoreQueryRotatedError as error:
                rotated = error
                logger.warning(HASH_REJECTED_MESSAGE, sha256_hash[:LOGGED_HASH_LENGTH])

        raise rotated or StoreQueryRotatedError(NO_HASH_MESSAGE)

    async def _request_grid(
        self, category_id: str, *, offset: int, size: int, sha256_hash: str, filter_by: tuple[str, ...]
    ) -> dict[str, Any]:
        operation_name = CATEGORY_GRID_RETRIEVE_OPERATION
        variables = {
            ID_KEY: category_id,
            PAGE_ARGS_VARIABLE: {SIZE_KEY: size, OFFSET_KEY: offset},
            SORT_BY_VARIABLE: INSERTION_IMMUNE_SORT,
            FILTER_BY_VARIABLE: list(filter_by),
            FACET_OPTIONS_KEY: [],
        }
        params = persisted_query_params(operation_name, variables, sha256_hash)
        headers = {
            LOCALE_OVERRIDE_HEADER: self._locale,
            APOLLO_REQUIRE_PREFLIGHT_HEADER: APOLLO_REQUIRE_PREFLIGHT_VALUE,
            APOLLO_OPERATION_NAME_HEADER: operation_name,
        }

        response = await self._client.get(self._endpoint, params=params, headers=headers)
        if response.status_code >= HTTPStatus.INTERNAL_SERVER_ERROR:
            raise StoreCatalogError(SERVER_ERROR_MESSAGE.format(status_code=response.status_code))

        payload: dict[str, Any] = response.json()
        _raise_for_store_errors(payload, operation_name)

        grid: dict[str, Any] = (payload.get(DATA_KEY) or {}).get(CATEGORY_GRID_RETRIEVE_OPERATION) or {}
        return grid


def _facet_census(grid: dict[str, Any], facet_name: str) -> dict[str, int] | None:
    for facet in grid.get(FACET_OPTIONS_KEY) or []:
        if facet.get(FACET_NAME_KEY) == facet_name:
            return {
                str(value.get(FACET_VALUE_KEY_KEY)): int(value.get(FACET_VALUE_COUNT_KEY) or 0)
                for value in facet.get(FACET_VALUES_KEY) or []
                if value.get(FACET_VALUE_KEY_KEY) is not None
            }
    return None


def _raise_for_ignored_filters(
    grid: dict[str, Any], filter_by: tuple[str, ...], total_count: int, category_id: str
) -> None:
    for filter_expression in filter_by:
        facet_name, _, facet_key = filter_expression.partition(FILTER_SEPARATOR)
        census = _facet_census(grid, facet_name)
        if census is None:
            continue

        if facet_key not in census:
            raise StoreFilterIgnoredError(
                FILTER_VALUE_MISSING_MESSAGE.format(
                    filter_expression=filter_expression,
                    category_id=category_id,
                    facet_key=facet_key,
                    facet_name=facet_name,
                    offered=sorted(census),
                )
            )

        expected = census[facet_key]
        if expected != total_count:
            raise StoreFilterIgnoredError(
                FILTER_IGNORED_MESSAGE.format(
                    filter_expression=filter_expression,
                    category_id=category_id,
                    expected=expected,
                    total_count=total_count,
                )
            )


def _raise_for_store_errors(payload: dict[str, Any], operation_name: str) -> None:
    message = payload.get(MESSAGE_KEY)
    if isinstance(message, str) and NOT_WHITELISTED_MARKER in message.lower():
        raise StoreQueryRotatedError(
            HASH_NOT_WHITELISTED_MESSAGE.format(operation_name=operation_name, detail=message.strip())
        )

    errors = payload.get(ERRORS_KEY)
    if errors:
        detail = str(errors[0].get(MESSAGE_KEY, UNKNOWN_ERROR_DETAIL)).strip()
        if any(_is_persisted_query_not_found(error) for error in errors):
            raise StoreQueryRotatedError(HASH_NOT_FOUND_MESSAGE.format(operation_name=operation_name, detail=detail))
        raise StoreCatalogError(OPERATION_FAILED_MESSAGE.format(operation_name=operation_name, detail=detail))


def _is_persisted_query_not_found(error: Mapping[str, Any]) -> bool:
    extensions = error.get(EXTENSIONS_KEY) or {}
    return (
        extensions.get(CODE_KEY) == PERSISTED_QUERY_NOT_FOUND_CODE
        or error.get(MESSAGE_KEY) == PERSISTED_QUERY_NOT_FOUND_MESSAGE
    )


def _product_name(raw: dict[str, Any]) -> str | None:
    name = raw.get(NAME_KEY)
    if not isinstance(name, str):
        return None

    return name.strip() or None


def _to_price(node: Any) -> StorePrice | None:
    if not isinstance(node, dict):
        return None
    is_free = node.get(IS_FREE_KEY)
    tied_to_subscription = node.get(IS_TIED_TO_SUBSCRIPTION_KEY)
    discount_text = node.get(DISCOUNT_TEXT_KEY)
    return StorePrice(
        is_free=is_free if isinstance(is_free, bool) else None,
        tied_to_subscription=tied_to_subscription if isinstance(tied_to_subscription, bool) else None,
        base_cents=parse_price_cents(node.get(BASE_PRICE_KEY)),
        discounted_cents=parse_price_cents(node.get(DISCOUNTED_PRICE_KEY)),
        discount_text=discount_text if isinstance(discount_text, str) and discount_text.strip() else None,
    )


def _to_product(raw: dict[str, Any]) -> StoreProduct:
    return StoreProduct(
        product_id=str(raw[ID_KEY]),
        name=_product_name(raw),
        platforms=tuple(str(platform) for platform in (raw.get(PLATFORMS_KEY) or [])),
        np_title_id=str(raw[NP_TITLE_ID_KEY]) if raw.get(NP_TITLE_ID_KEY) else None,
        cover_image_url=cover_image_url(raw.get(MEDIA_KEY)),
        classification=str(raw[CLASSIFICATION_KEY]) if raw.get(CLASSIFICATION_KEY) else None,
        raw=raw,
        price=_to_price(raw.get(PRICE_KEY)),
    )
