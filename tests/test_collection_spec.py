from __future__ import annotations

import json

from curator.collections.collection_spec import FILTER_LIST_KIND, CollectionSpec, spec_snapshot
from curator.collections.filter_predicate import GenreIn, predicate_to_dict
from curator.testing.generated import new_console_id, new_genre_name, new_review_score


def test_a_run_snapshot_survives_a_json_round_trip_unchanged() -> None:
    genre = new_genre_name()
    spec = CollectionSpec(
        kind=FILTER_LIST_KIND,
        genre_filter=(genre,),
        filter_predicate=GenreIn(values=(genre,)),
        exclude_installed_on=(new_console_id(),),
    )

    snapshot = spec_snapshot(spec)

    assert json.loads(json.dumps(snapshot)) == snapshot


def test_a_run_snapshot_carries_every_spec_value() -> None:
    genre, console_id, min_score = new_genre_name(), new_console_id(), new_review_score()
    predicate = GenreIn(values=(genre,))
    spec = CollectionSpec(
        kind=FILTER_LIST_KIND,
        genre_filter=(genre,),
        min_score=min_score,
        filter_predicate=predicate,
        exclude_installed_on=(console_id,),
    )

    values = list(spec_snapshot(spec).values())

    assert FILTER_LIST_KIND in values
    assert [genre] in values
    assert min_score in values
    assert predicate_to_dict(predicate) in values
    assert [console_id] in values
