from __future__ import annotations

from collections.abc import Callable
from typing import Final

from curator.collections.game_candidate import GameCandidate
from curator.scoring.scoring_service import COMPOSITE_MIN

SortKey = Callable[[GameCandidate], tuple[object, ...]]

COMPOSITE_DESC: Final = "composite_desc"

UNKNOWN_SORT_ORDER_MESSAGE: Final = "Unknown sort_order {!r}; expected one of {}"

_SORT_ORDERS: Final[dict[str, SortKey]] = {
    COMPOSITE_DESC: lambda candidate: (
        candidate.composite_score is not None,
        candidate.composite_score or COMPOSITE_MIN,
    ),
}


def resolve_sort_key(sort_order: str | None, default: SortKey) -> SortKey:
    if sort_order is None:
        return default
    try:
        return _SORT_ORDERS[sort_order]
    except KeyError:
        raise ValueError(UNKNOWN_SORT_ORDER_MESSAGE.format(sort_order, sorted(_SORT_ORDERS))) from None
