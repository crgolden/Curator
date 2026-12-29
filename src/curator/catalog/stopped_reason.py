from __future__ import annotations

from enum import StrEnum
from typing import Literal


class WalkStoppedReason(StrEnum):
    QUERY_ROTATED = "query_rotated"
    FILTER_NOT_APPLIED = "filter_not_applied"
    NO_PRODUCTS = "no_products"
    PAGE_BUDGET_EXHAUSTED = "page_budget_exhausted"
    CATEGORY_RENAMED = "category_renamed"


BackfillStoppedReason = Literal[
    WalkStoppedReason.QUERY_ROTATED,
    WalkStoppedReason.FILTER_NOT_APPLIED,
    WalkStoppedReason.NO_PRODUCTS,
    WalkStoppedReason.PAGE_BUDGET_EXHAUSTED,
]
