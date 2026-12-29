from __future__ import annotations

import math
from typing import Any

import pytest

from curator.collections.filter_predicate import (
    AND_OP,
    GENRE_IN_OP,
    NODE_SHAPE_MESSAGE,
    NODES_MESSAGE,
    OR_OP,
    PREDICATE_NODES_KEY,
    PREDICATE_OP_KEY,
    PREDICATE_THRESHOLD_KEY,
    PREDICATE_VALUES_KEY,
    SCORE_AT_LEAST_OP,
    STRING_LIST_MESSAGE,
    THRESHOLD_MESSAGE,
    TIER_IN_OP,
    UNKNOWN_OP_MESSAGE,
    And,
    GenreIn,
    Or,
    ScoreAtLeast,
    TierIn,
    evaluate,
    parse_predicate,
    predicate_to_dict,
)
from curator.collections.game_candidate import GameCandidate
from curator.testing.generated import (
    lowercase_token,
    new_game_id,
    new_game_title,
    new_genre_name,
    new_positive_count,
    new_review_score,
    new_size_gb,
)
from curator.testing.message_patterns import exactly


def _candidate(*, genre, aaa_tier, composite_score=None):
    return GameCandidate(
        game_id=new_game_id(),
        title=new_game_title(),
        genre=genre,
        aaa_tier=aaa_tier,
        franchise=lowercase_token(),
        composite_score=composite_score,
        rank_score=new_positive_count(),
        size_gb=new_size_gb(),
    )


def test_genre_in_matches_case_insensitively():
    genre = new_genre_name()
    other_genre = new_genre_name()
    tier = lowercase_token()
    assert evaluate(GenreIn(values=(genre.upper(),)), _candidate(genre=genre.lower(), aaa_tier=tier)) is True
    assert evaluate(GenreIn(values=(genre.upper(),)), _candidate(genre=other_genre, aaa_tier=tier)) is False


def test_genre_in_excludes_a_game_with_no_genre():
    predicate = GenreIn(values=(new_genre_name(),))

    assert evaluate(predicate, _candidate(genre=None, aaa_tier=lowercase_token())) is False


def test_tier_in_matches_any_listed_tier():
    genre = new_genre_name()
    listed_tier = lowercase_token()
    other_listed_tier = lowercase_token()
    unlisted_tier = lowercase_token()
    predicate = TierIn(values=(other_listed_tier, listed_tier))
    assert evaluate(predicate, _candidate(genre=genre, aaa_tier=listed_tier)) is True
    assert evaluate(predicate, _candidate(genre=genre, aaa_tier=unlisted_tier)) is False


def test_score_at_least_excludes_unscored_games():
    genre = new_genre_name()
    tier = lowercase_token()
    threshold = new_review_score()
    just_below_threshold = math.nextafter(threshold, -math.inf)
    predicate = ScoreAtLeast(threshold=threshold)
    assert evaluate(predicate, _candidate(genre=genre, aaa_tier=tier, composite_score=None)) is False
    assert evaluate(predicate, _candidate(genre=genre, aaa_tier=tier, composite_score=just_below_threshold)) is False
    assert evaluate(predicate, _candidate(genre=genre, aaa_tier=tier, composite_score=threshold)) is True


def test_and_requires_every_child():
    genre = new_genre_name()
    tier = lowercase_token()
    other_tier = lowercase_token()
    predicate = And(nodes=(GenreIn(values=(genre,)), TierIn(values=(tier,))))
    assert evaluate(predicate, _candidate(genre=genre, aaa_tier=tier)) is True
    assert evaluate(predicate, _candidate(genre=genre, aaa_tier=other_tier)) is False


def test_or_requires_only_one_child():
    genre = new_genre_name()
    other_genre = new_genre_name()
    tier = lowercase_token()
    other_tier = lowercase_token()
    predicate = Or(nodes=(GenreIn(values=(genre,)), TierIn(values=(tier,))))
    assert evaluate(predicate, _candidate(genre=other_genre, aaa_tier=tier)) is True
    assert evaluate(predicate, _candidate(genre=other_genre, aaa_tier=other_tier)) is False


def test_criterion_shape_genre_set_or_action_and_indie():
    set_genre = new_genre_name()
    other_set_genre = new_genre_name()
    action_genre = new_genre_name()
    unlisted_genre = new_genre_name()
    indie_tier = lowercase_token()
    other_tier = lowercase_token()
    predicate = Or(
        nodes=(
            GenreIn(values=(set_genre, other_set_genre)),
            And(nodes=(GenreIn(values=(action_genre,)), TierIn(values=(indie_tier,)))),
        )
    )

    assert evaluate(predicate, _candidate(genre=set_genre, aaa_tier=other_tier)) is True
    assert evaluate(predicate, _candidate(genre=action_genre, aaa_tier=indie_tier)) is True
    assert evaluate(predicate, _candidate(genre=action_genre, aaa_tier=other_tier)) is False
    assert evaluate(predicate, _candidate(genre=unlisted_genre, aaa_tier=indie_tier)) is False


def test_predicate_to_dict_and_parse_predicate_round_trip():
    predicate = Or(
        nodes=(
            GenreIn(values=(new_genre_name(), new_genre_name())),
            And(
                nodes=(
                    GenreIn(values=(new_genre_name(),)),
                    TierIn(values=(lowercase_token(),)),
                    ScoreAtLeast(threshold=new_review_score()),
                )
            ),
        )
    )

    assert parse_predicate(predicate_to_dict(predicate)) == predicate


_GENRES_REFUSED = STRING_LIST_MESSAGE.format(op=GENRE_IN_OP, key=PREDICATE_VALUES_KEY)
_TIERS_REFUSED = STRING_LIST_MESSAGE.format(op=TIER_IN_OP, key=PREDICATE_VALUES_KEY)


@pytest.mark.parametrize(
    ("raw", "message"),
    [
        ({}, NODE_SHAPE_MESSAGE),
        ({PREDICATE_OP_KEY: GENRE_IN_OP}, _GENRES_REFUSED),
        ({PREDICATE_OP_KEY: GENRE_IN_OP, PREDICATE_VALUES_KEY: []}, _GENRES_REFUSED),
        ({PREDICATE_OP_KEY: GENRE_IN_OP, PREDICATE_VALUES_KEY: [new_positive_count()]}, _GENRES_REFUSED),
        ({PREDICATE_OP_KEY: TIER_IN_OP, PREDICATE_VALUES_KEY: lowercase_token()}, _TIERS_REFUSED),
        ({PREDICATE_OP_KEY: SCORE_AT_LEAST_OP}, THRESHOLD_MESSAGE),
        ({PREDICATE_OP_KEY: SCORE_AT_LEAST_OP, PREDICATE_THRESHOLD_KEY: lowercase_token()}, THRESHOLD_MESSAGE),
        ({PREDICATE_OP_KEY: SCORE_AT_LEAST_OP, PREDICATE_THRESHOLD_KEY: True}, THRESHOLD_MESSAGE),
        ({PREDICATE_OP_KEY: AND_OP, PREDICATE_NODES_KEY: []}, NODES_MESSAGE.format(op=AND_OP)),
        ({PREDICATE_OP_KEY: OR_OP, PREDICATE_NODES_KEY: lowercase_token()}, NODES_MESSAGE.format(op=OR_OP)),
    ],
)
def test_parse_predicate_rejects_malformed_input(raw, message):
    with pytest.raises(ValueError, match=exactly(message)):
        parse_predicate(raw)


def test_parse_predicate_rejects_a_node_that_is_not_an_object():
    not_an_object: Any = lowercase_token()

    with pytest.raises(ValueError, match=exactly(NODE_SHAPE_MESSAGE)):
        parse_predicate(not_an_object)


def test_parse_predicate_rejects_an_unknown_op():
    op = lowercase_token()

    with pytest.raises(ValueError, match=exactly(UNKNOWN_OP_MESSAGE.format(op=op))):
        parse_predicate({PREDICATE_OP_KEY: op})


def test_parse_predicate_rejects_an_unknown_op_inside_a_combinator():
    op = lowercase_token()

    with pytest.raises(ValueError, match=exactly(UNKNOWN_OP_MESSAGE.format(op=op))):
        parse_predicate({PREDICATE_OP_KEY: AND_OP, PREDICATE_NODES_KEY: [{PREDICATE_OP_KEY: op}]})
