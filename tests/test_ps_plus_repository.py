from curator.catalog.ps_plus_repository import _earliest_only_when_no_value_is_missing
from curator.testing.generated import new_short_interval, new_utc_instant


def test_the_window_opens_at_the_earliest_completion_when_every_category_reports_one() -> None:
    earliest = new_utc_instant()
    latest = earliest + new_short_interval()

    assert _earliest_only_when_no_value_is_missing([latest, earliest]) == earliest


def test_one_category_without_a_previous_completion_withholds_the_window_from_all_of_them() -> None:
    only_completion = new_utc_instant()

    assert _earliest_only_when_no_value_is_missing([only_completion, None]) is None


def test_no_categories_at_all_withholds_the_window() -> None:
    assert _earliest_only_when_no_value_is_missing([]) is None
