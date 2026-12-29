from __future__ import annotations

import pytest

from curator.psn._identity import PROFILE_URI, SELF_PATH_ID
from curator.psn.identifiers import (
    ACCOUNT_ID_MESSAGE,
    GROUP_ID_MESSAGE,
    NP_COMMUNICATION_ID_MESSAGE,
    ONLINE_ID_MESSAGE,
    TROPHY_GROUP_MESSAGE,
    InvalidPsnIdentifierError,
    validate_account_id,
    validate_group_id,
    validate_np_communication_id,
    validate_online_id,
    validate_trophy_group,
)
from curator.psn.mutation_service import group_member_url
from curator.psn.session import TRAVERSAL_MESSAGE, PsnSession
from curator.testing.generated import new_direct_message_group_id, new_group_id
from curator.testing.message_patterns import exactly
from curator.testing.psn_identifier_samples import (
    ACCOUNT_IDS,
    ENCODED_TRAVERSALS,
    NOT_ACCOUNT_IDS,
    NOT_GROUP_IDS,
    NOT_NP_COMMUNICATION_IDS,
    NOT_ONLINE_IDS,
    NOT_TROPHY_GROUPS,
    NP_COMMUNICATION_IDS,
    ONLINE_IDS,
    TROPHY_GROUPS,
)


@pytest.mark.parametrize("value", ACCOUNT_IDS)
def test_account_id_accepts_digits_up_to_twenty(value):
    assert validate_account_id(value) == value


@pytest.mark.parametrize("value", NOT_ACCOUNT_IDS)
def test_account_id_rejects_anything_else(value):
    with pytest.raises(InvalidPsnIdentifierError) as refused:
        validate_account_id(value)

    assert str(refused.value) == ACCOUNT_ID_MESSAGE


@pytest.mark.parametrize("value", ONLINE_IDS)
def test_online_id_accepts_psns_letter_digit_underscore_hyphen_alphabet(value):
    assert validate_online_id(value) == value


@pytest.mark.parametrize("value", NOT_ONLINE_IDS)
def test_online_id_rejects_out_of_range_lengths_and_path_characters(value):
    with pytest.raises(InvalidPsnIdentifierError) as refused:
        validate_online_id(value)

    assert str(refused.value) == ONLINE_ID_MESSAGE


@pytest.mark.parametrize("value", NP_COMMUNICATION_IDS)
def test_np_communication_id_accepts_the_npwr_shape(value):
    assert validate_np_communication_id(value) == value


@pytest.mark.parametrize("value", NOT_NP_COMMUNICATION_IDS)
def test_np_communication_id_rejects_everything_else(value):
    with pytest.raises(InvalidPsnIdentifierError) as refused:
        validate_np_communication_id(value)

    assert str(refused.value) == NP_COMMUNICATION_ID_MESSAGE


@pytest.mark.parametrize("value", TROPHY_GROUPS)
def test_trophy_group_accepts_alphanumeric_selectors(value):
    assert validate_trophy_group(value) == value


@pytest.mark.parametrize("value", NOT_TROPHY_GROUPS)
def test_trophy_group_rejects_everything_else(value):
    with pytest.raises(InvalidPsnIdentifierError) as refused:
        validate_trophy_group(value)

    assert str(refused.value) == TROPHY_GROUP_MESSAGE


def test_group_id_accepts_a_derived_one_to_one_dm_id():
    value = new_direct_message_group_id()

    assert validate_group_id(value) == value


def test_group_id_accepts_a_server_allocated_multi_member_id():
    value = new_group_id()

    assert validate_group_id(value) == value


@pytest.mark.parametrize("value", NOT_GROUP_IDS)
def test_group_id_rejects_anything_matching_neither_shape(value):
    with pytest.raises(InvalidPsnIdentifierError) as refused:
        validate_group_id(value)

    assert str(refused.value) == GROUP_ID_MESSAGE


@pytest.mark.parametrize("traversal", ENCODED_TRAVERSALS)
def test_verified_url_rejects_an_encoded_or_backslashed_traversal_segment(traversal):
    url = f"{PROFILE_URI}/{traversal}"

    with pytest.raises(ValueError, match=exactly(TRAVERSAL_MESSAGE)):
        PsnSession._verified_url(url)


def test_verified_url_allows_an_ordinary_psn_path():
    url = group_member_url(new_group_id(), SELF_PATH_ID)

    assert PsnSession._verified_url(url) == url
