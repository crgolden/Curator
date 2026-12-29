from __future__ import annotations

import json

import pytest

from curator.psn.npsso import (
    MALFORMED_NPSSO_MESSAGE,
    MISSING_NPSSO_MESSAGE,
    NPSSO_KEY,
    NpssoError,
    parse_npsso,
)
from curator.testing.generated import lowercase_token, new_blank, new_npsso


def test_parse_npsso_raw_token_passthrough():
    token = new_npsso()
    assert parse_npsso(token) == token


def test_parse_npsso_unwraps_json_blob():
    token = new_npsso()
    assert parse_npsso(json.dumps({NPSSO_KEY: token})) == token


def test_parse_npsso_malformed_json_raises():
    malformed = f"{{{new_npsso()}"
    with pytest.raises(NpssoError) as refused:
        parse_npsso(malformed)

    assert str(refused.value) == MALFORMED_NPSSO_MESSAGE


def test_parse_npsso_missing_key_raises():
    without_npsso_key = json.dumps({lowercase_token(): lowercase_token()})
    with pytest.raises(NpssoError) as refused:
        parse_npsso(without_npsso_key)

    assert str(refused.value) == MISSING_NPSSO_MESSAGE


def test_parse_npsso_strips_whitespace():
    token = new_npsso()
    assert parse_npsso(f"{new_blank()}{token}{new_blank()}") == token


def test_parse_npsso_null_npsso_value_raises():
    without_npsso_value = json.dumps({NPSSO_KEY: None})
    with pytest.raises(NpssoError) as refused:
        parse_npsso(without_npsso_value)

    assert str(refused.value) == MISSING_NPSSO_MESSAGE
