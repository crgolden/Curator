from __future__ import annotations

import pytest

from curator.catalog.title_normalization import (
    TRADEMARK_LETTERS,
    TRADEMARK_SYMBOLS,
    edition_family,
    normalize_name,
    normalized_title,
)
from curator.testing.generated import lowercase_token, new_accented_letter_and_its_base, new_blank


@pytest.mark.parametrize("marker", list(TRADEMARK_SYMBOLS))
def test_normalize_name_strips_a_trailing_trademark_marker(marker: str) -> None:
    title = lowercase_token()

    assert normalize_name(f"{title}{marker}") == title


def test_normalize_name_strips_the_trademark_letters_and_the_parentheses_that_held_them() -> None:
    title = lowercase_token()

    assert normalize_name(f"{title} ({TRADEMARK_LETTERS})") == title


def test_edition_family_drops_every_edition_keyword_and_the_space_it_leaves() -> None:
    base = f"{lowercase_token()} {lowercase_token()}"
    first_keyword = f"{lowercase_token()} {lowercase_token()}"
    second_keyword = f"{lowercase_token()} {lowercase_token()}"

    assert edition_family(f"{base} {first_keyword} {second_keyword}", [first_keyword, second_keyword]) == base


def test_edition_family_lowers_the_name_before_matching_the_way_functions_does() -> None:
    base = lowercase_token()
    keyword = f"{lowercase_token()} {lowercase_token()}"

    assert edition_family(f"{base.upper()} {keyword.upper()}", [keyword]) == base


def test_normalize_name_keeps_the_trademark_letters_inside_a_word() -> None:
    title = f"{lowercase_token()}{TRADEMARK_LETTERS}{lowercase_token()}"

    assert normalize_name(title) == title


def test_normalize_name_drops_accents_the_way_the_ingestion_runtime_does() -> None:
    accented, base = new_accented_letter_and_its_base()
    rest = lowercase_token()

    assert normalize_name(f"{accented}{rest}") == f"{base}{rest}"


def test_normalize_name_collapses_inner_whitespace_and_trims_the_ends() -> None:
    first_word = lowercase_token()
    second_word = lowercase_token()
    name = f"{new_blank()}{first_word}{new_blank()}{second_word}{new_blank()}"

    assert normalize_name(name) == f"{first_word} {second_word}"


def test_normalize_name_answers_none_for_no_name() -> None:
    assert normalize_name(None) is None


def test_normalize_name_answers_none_for_a_blank_name() -> None:
    assert normalize_name(new_blank()) is None


def test_normalize_name_answers_none_when_only_trademark_markers_are_left() -> None:
    assert normalize_name(TRADEMARK_SYMBOLS) is None


def test_normalized_title_is_the_lower_case_display_form() -> None:
    title = lowercase_token().upper()

    assert normalized_title(f"{new_blank()}{title}{new_blank()}") == title.lower()
