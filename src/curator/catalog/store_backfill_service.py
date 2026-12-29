from __future__ import annotations

import asyncio
import logging
from collections.abc import Mapping, Sequence
from dataclasses import dataclass, field
from typing import Final, Protocol

from curator.catalog.stopped_reason import BackfillStoppedReason, WalkStoppedReason
from curator.logger_name import CURATOR_LOGGER_NAME
from curator.psn.store_client import (
    FULL_GAME_FILTER,
    StoreCatalogClient,
    StoreCategoryPage,
    StoreFilterIgnoredError,
    StoreProduct,
    StoreQueryRotatedError,
)
from curator.query_params import NO_OFFSET

logger = logging.getLogger(CURATOR_LOGGER_NAME)

PAGE_SIZE: Final = 100

DEFAULT_PAGE_DELAY_SECONDS: Final = 0.5

HASHES_REJECTED_MESSAGE: Final = "Store backfill halted: every persisted-query hash rejected"
FILTER_IGNORED_MESSAGE: Final = "Store backfill halted: the full-game filter was not honored"
NO_PRODUCTS_MESSAGE: Final = (
    "Store backfill of category %s read a first page containing no products at all. "
    "The storefront answered, so this is not a transport failure -- the id is most "
    "likely not a category, or is one that publishes nothing."
)
SHORTFALL_MESSAGE: Final = (
    "Store backfill of category %s saw %d of %d products; %d were missed because the "
    "category changed mid-walk. Re-run to pick them up."
)

_CATEGORY_INDEPENDENT_STOPS: frozenset[BackfillStoppedReason] = frozenset(
    {WalkStoppedReason.QUERY_ROTATED, WalkStoppedReason.FILTER_NOT_APPLIED}
)


def next_page_offset(page: StoreCategoryPage, requested_offset: int) -> int:
    return (page.offset if page.offset >= requested_offset else requested_offset) + max(len(page.products), 1)


class CatalogBackfillWriter(Protocol):
    async def backfill_store_products(self, products: Sequence[StoreProduct]) -> tuple[int, int]: ...


@dataclass(frozen=True, slots=True)
class BackfillProgress:
    category_id: str
    next_offset: int
    completed: bool
    pages_read: int = 0
    products_seen: int = 0
    games_created: int = 0
    covers_cached: int = 0
    stopped_reason: BackfillStoppedReason | None = None
    distinct_products: int = 0
    reported_total: int | None = None
    start_offset: int = NO_OFFSET

    @property
    def coverage_shortfall(self) -> int:
        if self.reported_total is None or not self.completed:
            return 0
        expected = max(self.reported_total - self.start_offset, 0)
        return max(expected - self.distinct_products, 0)


@dataclass
class BackfillSummary:
    categories: list[BackfillProgress] = field(default_factory=list)

    @property
    def games_created(self) -> int:
        return sum(progress.games_created for progress in self.categories)

    @property
    def covers_cached(self) -> int:
        return sum(progress.covers_cached for progress in self.categories)

    @property
    def completed(self) -> bool:
        return all(progress.completed for progress in self.categories)


class StoreBackfillService:
    def __init__(
        self,
        client: StoreCatalogClient,
        repository: CatalogBackfillWriter,
        *,
        page_delay_seconds: float = DEFAULT_PAGE_DELAY_SECONDS,
    ) -> None:
        self._client = client
        self._repository = repository
        self._page_delay_seconds = page_delay_seconds

    async def backfill_category(
        self, category_id: str, *, start_offset: int = NO_OFFSET, max_pages: int | None = None
    ) -> BackfillProgress:
        offset = start_offset
        pages_read = 0
        products_seen = 0
        games_created = 0
        covers_cached = 0
        seen_product_ids: set[str] = set()
        reported_total: int | None = None

        while max_pages is None or pages_read < max_pages:
            try:
                page = await self._client.category_page(
                    category_id, offset=offset, size=PAGE_SIZE, filter_by=(FULL_GAME_FILTER,)
                )
            except StoreQueryRotatedError:
                logger.exception(HASHES_REJECTED_MESSAGE)
                return self._progress(
                    category_id,
                    next_offset=offset,
                    completed=False,
                    pages_read=pages_read,
                    products_seen=products_seen,
                    games_created=games_created,
                    covers_cached=covers_cached,
                    stopped_reason=WalkStoppedReason.QUERY_ROTATED,
                    seen_product_ids=seen_product_ids,
                    reported_total=reported_total,
                    start_offset=start_offset,
                )
            except StoreFilterIgnoredError:
                logger.exception(FILTER_IGNORED_MESSAGE)
                return self._progress(
                    category_id,
                    next_offset=offset,
                    completed=False,
                    pages_read=pages_read,
                    products_seen=products_seen,
                    games_created=games_created,
                    covers_cached=covers_cached,
                    stopped_reason=WalkStoppedReason.FILTER_NOT_APPLIED,
                    seen_product_ids=seen_product_ids,
                    reported_total=reported_total,
                    start_offset=start_offset,
                )

            pages_read += 1
            products_seen += len(page.products)
            reported_total = page.total_count
            seen_product_ids.update(product.product_id for product in page.products)

            full_games = [product for product in page.products if product.is_full_game]
            if full_games:
                created, cached = await self._repository.backfill_store_products(full_games)
                games_created += created
                covers_cached += cached

            offset = self._next_offset(page, offset)
            if page.is_last or not page.products:
                return self._finish(
                    category_id,
                    next_offset=offset,
                    pages_read=pages_read,
                    products_seen=products_seen,
                    games_created=games_created,
                    covers_cached=covers_cached,
                    seen_product_ids=seen_product_ids,
                    reported_total=reported_total,
                    start_offset=start_offset,
                )

            if self._page_delay_seconds:
                await asyncio.sleep(self._page_delay_seconds)

        return self._progress(
            category_id,
            next_offset=offset,
            completed=False,
            pages_read=pages_read,
            products_seen=products_seen,
            games_created=games_created,
            covers_cached=covers_cached,
            stopped_reason=WalkStoppedReason.PAGE_BUDGET_EXHAUSTED,
            seen_product_ids=seen_product_ids,
            reported_total=reported_total,
            start_offset=start_offset,
        )

    async def backfill(
        self,
        category_ids: Sequence[str],
        *,
        max_pages_per_category: int | None = None,
        start_offsets: Mapping[str, int] | None = None,
    ) -> BackfillSummary:
        offsets = start_offsets or {}
        summary = BackfillSummary()
        for category_id in category_ids:
            progress = await self.backfill_category(
                category_id, start_offset=offsets.get(category_id, NO_OFFSET), max_pages=max_pages_per_category
            )
            summary.categories.append(progress)
            if progress.stopped_reason in _CATEGORY_INDEPENDENT_STOPS:
                break
        return summary

    @staticmethod
    def _next_offset(page: StoreCategoryPage, requested_offset: int) -> int:
        return next_page_offset(page, requested_offset)

    @staticmethod
    def _finish(
        category_id: str,
        *,
        next_offset: int,
        pages_read: int,
        products_seen: int,
        games_created: int,
        covers_cached: int,
        seen_product_ids: set[str],
        reported_total: int | None,
        start_offset: int,
    ) -> BackfillProgress:
        walked_the_whole_category_and_found_nothing = products_seen == 0 and start_offset == NO_OFFSET
        progress = StoreBackfillService._progress(
            category_id,
            next_offset=next_offset,
            completed=not walked_the_whole_category_and_found_nothing,
            pages_read=pages_read,
            products_seen=products_seen,
            games_created=games_created,
            covers_cached=covers_cached,
            stopped_reason=WalkStoppedReason.NO_PRODUCTS if walked_the_whole_category_and_found_nothing else None,
            seen_product_ids=seen_product_ids,
            reported_total=reported_total,
            start_offset=start_offset,
        )
        if walked_the_whole_category_and_found_nothing:
            logger.warning(NO_PRODUCTS_MESSAGE, category_id)
        if progress.coverage_shortfall:
            logger.warning(
                SHORTFALL_MESSAGE,
                category_id,
                progress.distinct_products,
                progress.reported_total,
                progress.coverage_shortfall,
            )
        return progress

    @staticmethod
    def _progress(
        category_id: str,
        *,
        next_offset: int,
        completed: bool,
        pages_read: int,
        products_seen: int,
        games_created: int,
        covers_cached: int,
        stopped_reason: BackfillStoppedReason | None,
        seen_product_ids: set[str],
        reported_total: int | None,
        start_offset: int,
    ) -> BackfillProgress:
        return BackfillProgress(
            category_id=category_id,
            next_offset=next_offset,
            completed=completed,
            pages_read=pages_read,
            products_seen=products_seen,
            games_created=games_created,
            covers_cached=covers_cached,
            stopped_reason=stopped_reason,
            distinct_products=len(seen_product_ids),
            reported_total=reported_total,
            start_offset=start_offset,
        )
