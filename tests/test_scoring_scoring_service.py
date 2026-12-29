from __future__ import annotations

import math
from statistics import fmean

import pytest

from curator.scoring.scoring_service import (
    COMPOSITE_MAX,
    COMPOSITE_MIN,
    F2P_PENALTY_POINTS,
    FRANCHISE_POINTS,
    HIGH_COMPOSITE_POINTS,
    HIGH_COMPOSITE_THRESHOLD,
    MID_COMPOSITE_POINTS,
    MID_COMPOSITE_THRESHOLD,
    NO_POINTS,
    PSN_RATING_MAX,
    PSN_RATING_MIN,
    composite_score,
    rank_score,
)
from curator.testing.generated import lowercase_token, new_review_score
from curator.testing.outside_values import (
    RULED_F2P_PENALTY_POINTS,
    RULED_FRANCHISE_POINTS,
    RULED_HIGH_COMPOSITE_POINTS,
    RULED_HIGH_COMPOSITE_THRESHOLD,
    RULED_MID_COMPOSITE_POINTS,
    RULED_MID_COMPOSITE_THRESHOLD,
)


def test_the_ruled_thresholds_and_points():
    assert HIGH_COMPOSITE_THRESHOLD == RULED_HIGH_COMPOSITE_THRESHOLD
    assert MID_COMPOSITE_THRESHOLD == RULED_MID_COMPOSITE_THRESHOLD
    assert HIGH_COMPOSITE_POINTS == RULED_HIGH_COMPOSITE_POINTS
    assert MID_COMPOSITE_POINTS == RULED_MID_COMPOSITE_POINTS
    assert FRANCHISE_POINTS == RULED_FRANCHISE_POINTS
    assert F2P_PENALTY_POINTS == RULED_F2P_PENALTY_POINTS


def test_all_three_sources_averaged():
    critical_score, oc_score = new_review_score(), new_review_score()

    composite = composite_score(critical_score, oc_score, PSN_RATING_MAX)

    assert composite == pytest.approx(fmean((critical_score, oc_score, COMPOSITE_MAX)))


def test_none_values_excluded_from_average():
    score = new_review_score()

    assert composite_score(score, None, None) == pytest.approx(score)
    assert composite_score(None, score, None) == pytest.approx(score)
    assert composite_score(None, None, PSN_RATING_MAX) == pytest.approx(COMPOSITE_MAX)


def test_all_none_returns_none():
    assert composite_score(None, None, None) is None


def test_psn_ratings_rescale_onto_the_composite_range():
    middle_rating = fmean((PSN_RATING_MIN, PSN_RATING_MAX))

    assert composite_score(None, None, PSN_RATING_MIN) == pytest.approx(COMPOSITE_MIN)
    assert composite_score(None, None, PSN_RATING_MAX) == pytest.approx(COMPOSITE_MAX)
    assert composite_score(None, None, middle_rating) == pytest.approx(fmean((COMPOSITE_MIN, COMPOSITE_MAX)))


def test_a_composite_from_the_high_threshold_up_earns_the_high_points():
    assert rank_score(HIGH_COMPOSITE_THRESHOLD, None, is_free_to_play=False) == HIGH_COMPOSITE_POINTS
    assert rank_score(COMPOSITE_MAX, None, is_free_to_play=False) == HIGH_COMPOSITE_POINTS


def test_a_composite_between_the_thresholds_earns_the_middle_points():
    just_below_high = math.nextafter(HIGH_COMPOSITE_THRESHOLD, -math.inf)

    assert rank_score(MID_COMPOSITE_THRESHOLD, None, is_free_to_play=False) == MID_COMPOSITE_POINTS
    assert rank_score(just_below_high, None, is_free_to_play=False) == MID_COMPOSITE_POINTS


def test_a_composite_below_the_middle_threshold_earns_no_points():
    just_below_middle = math.nextafter(MID_COMPOSITE_THRESHOLD, -math.inf)

    assert rank_score(just_below_middle, None, is_free_to_play=False) == NO_POINTS
    assert rank_score(COMPOSITE_MIN, None, is_free_to_play=False) == NO_POINTS


def test_no_composite_earns_no_points():
    assert rank_score(None, None, is_free_to_play=False) == NO_POINTS


def test_a_franchise_adds_its_points():
    points = rank_score(MID_COMPOSITE_THRESHOLD, lowercase_token(), is_free_to_play=False)

    assert points == MID_COMPOSITE_POINTS + FRANCHISE_POINTS


def test_a_free_game_loses_the_penalty_points():
    points = rank_score(HIGH_COMPOSITE_THRESHOLD, None, is_free_to_play=True)

    assert points == HIGH_COMPOSITE_POINTS - F2P_PENALTY_POINTS


def test_a_free_game_with_high_score_and_franchise():
    points = rank_score(HIGH_COMPOSITE_THRESHOLD, lowercase_token(), is_free_to_play=True)

    assert points == HIGH_COMPOSITE_POINTS + FRANCHISE_POINTS - F2P_PENALTY_POINTS
