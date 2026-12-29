from __future__ import annotations

from dataclasses import dataclass, fields
from typing import Any, Final

from curator.collections.filter_predicate import FilterPredicate, predicate_to_dict

CAPACITY_FILL_KIND: Final = "capacity_fill"
FILTER_LIST_KIND: Final = "filter_list"
COLLECTION_KINDS: Final = (CAPACITY_FILL_KIND, FILTER_LIST_KIND)


@dataclass(frozen=True, slots=True)
class CollectionSpec:
    kind: str
    console_id: str | None = None
    genre_filter: tuple[str, ...] = ()
    min_score: float | None = None
    aaa_tier_filter: str | None = None
    sort_order: str | None = None
    include_inactive: bool = False
    min_percent_completed: int | None = None
    filter_predicate: FilterPredicate | None = None
    exclude_installed_on: tuple[str, ...] = ()


def spec_snapshot(spec: CollectionSpec) -> dict[str, Any]:
    return {field.name: _snapshot_value(getattr(spec, field.name)) for field in fields(spec)}


def _snapshot_value(value: object) -> object:
    if isinstance(value, tuple):
        return list(value)
    if isinstance(value, FilterPredicate):
        return predicate_to_dict(value)
    return value
