from __future__ import annotations

from dataclasses import dataclass
from typing import Any, Final

from curator.collections.game_candidate import GameCandidate

PREDICATE_OP_KEY: Final = "op"
PREDICATE_VALUES_KEY: Final = "values"
PREDICATE_THRESHOLD_KEY: Final = "threshold"
PREDICATE_NODES_KEY: Final = "nodes"

GENRE_IN_OP: Final = "genre_in"
TIER_IN_OP: Final = "tier_in"
SCORE_AT_LEAST_OP: Final = "score_at_least"
AND_OP: Final = "and"
OR_OP: Final = "or"

NODE_SHAPE_MESSAGE: Final = "A filter predicate node must be an object with an 'op' field."
THRESHOLD_MESSAGE: Final = "score_at_least requires a numeric 'threshold'."
NODES_MESSAGE: Final = "'{op}' requires a non-empty 'nodes' list."
UNKNOWN_OP_MESSAGE: Final = "Unknown predicate op {op!r}."
STRING_LIST_MESSAGE: Final = "{op} requires a non-empty list of strings for '{key}'."


@dataclass(frozen=True, slots=True)
class GenreIn:
    values: tuple[str, ...]


@dataclass(frozen=True, slots=True)
class TierIn:
    values: tuple[str, ...]


@dataclass(frozen=True, slots=True)
class ScoreAtLeast:
    threshold: float


@dataclass(frozen=True, slots=True)
class And:
    nodes: tuple[FilterPredicate, ...]


@dataclass(frozen=True, slots=True)
class Or:
    nodes: tuple[FilterPredicate, ...]


FilterPredicate = GenreIn | TierIn | ScoreAtLeast | And | Or


def evaluate(predicate: FilterPredicate, candidate: GameCandidate) -> bool:
    if isinstance(predicate, GenreIn):
        allowed = {value.lower() for value in predicate.values}
        return candidate.genre is not None and candidate.genre.lower() in allowed
    if isinstance(predicate, TierIn):
        return candidate.aaa_tier in predicate.values
    if isinstance(predicate, ScoreAtLeast):
        return candidate.composite_score is not None and candidate.composite_score >= predicate.threshold
    if isinstance(predicate, And):
        return all(evaluate(node, candidate) for node in predicate.nodes)
    return any(evaluate(node, candidate) for node in predicate.nodes)


def predicate_to_dict(predicate: FilterPredicate) -> dict[str, Any]:
    if isinstance(predicate, GenreIn):
        return {PREDICATE_OP_KEY: GENRE_IN_OP, PREDICATE_VALUES_KEY: list(predicate.values)}
    if isinstance(predicate, TierIn):
        return {PREDICATE_OP_KEY: TIER_IN_OP, PREDICATE_VALUES_KEY: list(predicate.values)}
    if isinstance(predicate, ScoreAtLeast):
        return {PREDICATE_OP_KEY: SCORE_AT_LEAST_OP, PREDICATE_THRESHOLD_KEY: predicate.threshold}
    if isinstance(predicate, And):
        return {PREDICATE_OP_KEY: AND_OP, PREDICATE_NODES_KEY: [predicate_to_dict(node) for node in predicate.nodes]}
    return {PREDICATE_OP_KEY: OR_OP, PREDICATE_NODES_KEY: [predicate_to_dict(node) for node in predicate.nodes]}


def parse_predicate(raw: dict[str, Any]) -> FilterPredicate:
    if not isinstance(raw, dict) or PREDICATE_OP_KEY not in raw:
        raise ValueError(NODE_SHAPE_MESSAGE)
    op = raw[PREDICATE_OP_KEY]
    if op == GENRE_IN_OP:
        return GenreIn(values=_string_list(raw, PREDICATE_VALUES_KEY))
    if op == TIER_IN_OP:
        return TierIn(values=_string_list(raw, PREDICATE_VALUES_KEY))
    if op == SCORE_AT_LEAST_OP:
        threshold = raw.get(PREDICATE_THRESHOLD_KEY)
        if not isinstance(threshold, int | float) or isinstance(threshold, bool):
            raise ValueError(THRESHOLD_MESSAGE)
        return ScoreAtLeast(threshold=float(threshold))
    if op in (AND_OP, OR_OP):
        nodes = raw.get(PREDICATE_NODES_KEY)
        if not isinstance(nodes, list) or not nodes:
            raise ValueError(NODES_MESSAGE.format(op=op))
        children = tuple(parse_predicate(node) for node in nodes)
        return And(nodes=children) if op == AND_OP else Or(nodes=children)
    raise ValueError(UNKNOWN_OP_MESSAGE.format(op=op))


def _string_list(raw: dict[str, Any], key: str) -> tuple[str, ...]:
    values = raw.get(key)
    if not isinstance(values, list) or not values or not all(isinstance(value, str) for value in values):
        raise ValueError(STRING_LIST_MESSAGE.format(op=raw.get(PREDICATE_OP_KEY), key=key))
    return tuple(values)
