from __future__ import annotations

from typing import Final

PSN_RATING_MIN: Final = 1
PSN_RATING_MAX: Final = 5
COMPOSITE_MIN: Final = 0.0
COMPOSITE_MAX: Final = 100.0
COMPOSITE_DECIMALS: Final = 1

HIGH_COMPOSITE_THRESHOLD: Final = 85.0
MID_COMPOSITE_THRESHOLD: Final = 75.0
NO_POINTS: Final = 0
HIGH_COMPOSITE_POINTS: Final = 3
MID_COMPOSITE_POINTS: Final = 1
FRANCHISE_POINTS: Final = 1
F2P_PENALTY_POINTS: Final = 3


def composite_score(
    critical_score: float | None, oc_score: float | None, psn_rating: float | None = None
) -> float | None:
    normalized_psn = _normalized_psn_rating(psn_rating) if psn_rating is not None else None
    scores = [score for score in (critical_score, oc_score, normalized_psn) if score is not None]
    return sum(scores) / len(scores) if scores else None


def _normalized_psn_rating(psn_rating: float) -> float:
    share = (psn_rating - PSN_RATING_MIN) / (PSN_RATING_MAX - PSN_RATING_MIN)
    return round(share * COMPOSITE_MAX, COMPOSITE_DECIMALS)


def rank_score(composite: float | None, franchise: str | None, *, is_free_to_play: bool) -> int:
    points = NO_POINTS

    if composite is not None:
        if composite >= HIGH_COMPOSITE_THRESHOLD:
            points += HIGH_COMPOSITE_POINTS
        elif composite >= MID_COMPOSITE_THRESHOLD:
            points += MID_COMPOSITE_POINTS

    if franchise:
        points += FRANCHISE_POINTS

    if is_free_to_play:
        points -= F2P_PENALTY_POINTS

    return points
