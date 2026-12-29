from __future__ import annotations

from curator.collections.collection_spec import CollectionSpec
from curator.collections.filter_predicate import evaluate as evaluate_predicate
from curator.collections.game_candidate import GameCandidate
from curator.collections.sort_order import resolve_sort_key
from curator.scoring.scoring_service import COMPOSITE_MIN


def filter_candidates(
    candidates: list[GameCandidate], spec: CollectionSpec, *, completion_available: bool = False
) -> list[GameCandidate]:
    result = candidates
    if spec.filter_predicate is not None:
        result = [candidate for candidate in result if evaluate_predicate(spec.filter_predicate, candidate)]
    else:
        if spec.genre_filter:
            allowed = {genre.lower() for genre in spec.genre_filter}
            result = [
                candidate for candidate in result if candidate.genre is not None and candidate.genre.lower() in allowed
            ]
        if spec.min_score is not None:
            result = [
                candidate
                for candidate in result
                if candidate.composite_score is not None and candidate.composite_score >= spec.min_score
            ]
        if spec.aaa_tier_filter is not None:
            result = [candidate for candidate in result if candidate.aaa_tier == spec.aaa_tier_filter]
    if spec.min_percent_completed is not None and completion_available:
        result = [
            candidate
            for candidate in result
            if candidate.percent_completed is not None and candidate.percent_completed >= spec.min_percent_completed
        ]

    return result


def apply_filter_list(
    candidates: list[GameCandidate], spec: CollectionSpec, *, completion_available: bool = False
) -> list[GameCandidate]:
    result = filter_candidates(candidates, spec, completion_available=completion_available)
    key = resolve_sort_key(
        spec.sort_order, default=lambda candidate: (candidate.composite_score or COMPOSITE_MIN, candidate.rank_score)
    )
    return sorted(result, key=key, reverse=True)
