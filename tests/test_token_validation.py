from __future__ import annotations

import json
import time
import urllib.error
from collections.abc import Callable
from http import HTTPStatus
from typing import Any, Final

import pytest
from joserfc.errors import (
    BadSignatureError,
    ExpiredTokenError,
    InvalidClaimError,
    InvalidKeyIdError,
    JoseError,
)

from curator.settings import TRUE_SPELLING
from curator.testing.generated import (
    lowercase_token,
    new_access_token_lifetime_seconds,
    new_blank,
    new_email_address,
    new_endpoint_url,
    new_identity_sub,
    new_positive_count,
    new_url_on_host,
)
from curator.testing.signed_tokens import SigningKey, new_signing_key, published, unimportable_key_set
from curator.token_validation import (
    ADMIN_CLAIM,
    AUTHORITY_UNAVAILABLE_DETAIL,
    CLIENT_ID_CLAIM,
    EMAIL_CLAIM,
    EXPIRY_CLAIM,
    IAT_CLAIM,
    ISSUER_CLAIM,
    JWKS_URI_KEY,
    MISSING_IAT_MESSAGE,
    MISSING_SUB_MESSAGE,
    SCOPE_CLAIM,
    SUB_CLAIM,
    SUB_NOT_A_USER_ID_MESSAGE,
    TOKEN_ID_CLAIM,
    AuthorityUnavailableError,
    JwtValidator,
    TokenClaims,
    TokenError,
    discovery_url,
)

AUTHORITY: Final = new_endpoint_url()
DISCOVERY_URL: Final = discovery_url(AUTHORITY)
JWKS_URL: Final = new_url_on_host(lowercase_token())
SUB: Final = new_identity_sub()
EMAIL: Final = new_email_address()
FIRST_SCOPE: Final = lowercase_token()
SECOND_SCOPE: Final = lowercase_token()
SCOPES: Final = (FIRST_SCOPE, SECOND_SCOPE)


def _claims() -> dict[str, Any]:
    now = int(time.time())
    return {
        ISSUER_CLAIM: AUTHORITY,
        SUB_CLAIM: SUB,
        EMAIL_CLAIM: EMAIL,
        SCOPE_CLAIM: list(SCOPES),
        IAT_CLAIM: now,
        EXPIRY_CLAIM: now + new_access_token_lifetime_seconds(),
    }


def _claims_without(claim: str) -> dict[str, Any]:
    claims = _claims()
    del claims[claim]
    return claims


class FakeFetcher:
    def __init__(self, key_set: dict[str, Any]) -> None:
        self.answers: dict[str, dict[str, Any]] = {DISCOVERY_URL: {JWKS_URI_KEY: JWKS_URL}, JWKS_URL: key_set}
        self.urls: list[str] = []

    def __call__(self, url: str) -> dict[str, Any]:
        self.urls.append(url)
        return self.answers[url]


class FailingFetcher:
    def __init__(self, failure: Exception) -> None:
        self.failure = failure

    def __call__(self, url: str) -> dict[str, Any]:
        raise self.failure


class KeySetRefetchFails(FakeFetcher):
    def __init__(self, key_set: dict[str, Any], failure: Exception) -> None:
        super().__init__(key_set)
        self.failure = failure

    def __call__(self, url: str) -> dict[str, Any]:
        if url in self.urls and url == JWKS_URL:
            self.urls.append(url)
            raise self.failure
        return super().__call__(url)


def _validated(claims: dict[str, Any]) -> TokenClaims:
    key = new_signing_key()
    return JwtValidator(AUTHORITY, fetch_json=FakeFetcher(published(key))).validate(key.sign(claims))


def _validate_through(fetch_json: Callable[[str], dict[str, Any]], key: SigningKey) -> TokenClaims:
    return JwtValidator(AUTHORITY, fetch_json=fetch_json).validate(key.sign(_claims()))


def test_valid_token_is_accepted_and_claims_extracted():
    claims = _validated(_claims())

    assert claims.sub == SUB
    assert claims.email == EMAIL
    assert claims.scopes == SCOPES
    assert claims.has_scope(FIRST_SCOPE) is True
    assert claims.iat.tzinfo is not None
    assert claims.is_admin is False


def test_the_client_and_the_tokens_own_id_are_extracted():
    client_id, token_id = lowercase_token(), new_identity_sub()

    claims = _validated(_claims() | {CLIENT_ID_CLAIM: client_id, TOKEN_ID_CLAIM: token_id})

    assert claims.client_id == client_id
    assert claims.token_id == token_id


def test_wrong_signature_is_rejected():
    key = new_signing_key()
    impostor_with_the_same_kid = new_signing_key(key.kid)
    fetcher = FakeFetcher(published(key))

    with pytest.raises(TokenError) as refused:
        _validate_through(fetcher, impostor_with_the_same_kid)

    assert isinstance(refused.value.__cause__, BadSignatureError)


def test_wrong_issuer_is_rejected():
    claims = _claims() | {ISSUER_CLAIM: new_endpoint_url()}

    with pytest.raises(TokenError) as refused:
        _validated(claims)

    assert isinstance(refused.value.__cause__, InvalidClaimError)


def test_expired_token_is_rejected():
    expired_at = int(time.time()) - new_positive_count()
    claims = _claims() | {
        IAT_CLAIM: expired_at - new_access_token_lifetime_seconds(),
        EXPIRY_CLAIM: expired_at,
    }

    with pytest.raises(TokenError) as refused:
        _validated(claims)

    assert isinstance(refused.value.__cause__, ExpiredTokenError)


def test_scope_as_space_delimited_string_is_accepted():
    claims = _validated(_claims() | {SCOPE_CLAIM: f"{FIRST_SCOPE} {SECOND_SCOPE}"})

    assert claims.scopes == SCOPES


def test_scope_as_json_array_is_accepted():
    claims = _validated(_claims() | {SCOPE_CLAIM: [FIRST_SCOPE]})

    assert claims.scopes == (FIRST_SCOPE,)


def test_a_blank_scope_grants_no_scope():
    claims = _validated(_claims() | {SCOPE_CLAIM: new_blank()})

    assert claims.scopes == ()


def test_a_token_with_no_scope_claim_grants_no_scope():
    claims = _validated(_claims_without(SCOPE_CLAIM))

    assert claims.scopes == ()


@pytest.mark.parametrize("spelling", [True, TRUE_SPELLING])
def test_a_true_admin_claim_marks_the_caller_an_admin(spelling: object):
    claims = _validated(_claims() | {ADMIN_CLAIM: spelling})

    assert claims.is_admin is True


def test_the_true_spelling_of_an_admin_claim_is_read_whatever_its_case():
    claims = _validated(_claims() | {ADMIN_CLAIM: TRUE_SPELLING.upper()})

    assert claims.is_admin is True


def test_a_false_admin_claim_leaves_the_caller_no_admin():
    claims = _validated(_claims() | {ADMIN_CLAIM: False})

    assert claims.is_admin is False


def test_an_admin_claim_holding_other_text_leaves_the_caller_no_admin():
    claims = _validated(_claims() | {ADMIN_CLAIM: lowercase_token()})

    assert claims.is_admin is False


def test_an_admin_claim_holding_a_number_leaves_the_caller_no_admin():
    claims = _validated(_claims() | {ADMIN_CLAIM: new_positive_count()})

    assert claims.is_admin is False


def test_missing_sub_is_rejected():
    claims = _claims_without(SUB_CLAIM)

    with pytest.raises(TokenError) as refused:
        _validated(claims)

    assert str(refused.value) == MISSING_SUB_MESSAGE


def test_a_sub_that_is_not_a_user_id_is_rejected():
    claims = _claims() | {SUB_CLAIM: lowercase_token()}

    with pytest.raises(TokenError) as refused:
        _validated(claims)

    assert str(refused.value) == SUB_NOT_A_USER_ID_MESSAGE


def test_missing_iat_is_rejected():
    claims = _claims_without(IAT_CLAIM)

    with pytest.raises(TokenError) as refused:
        _validated(claims)

    assert str(refused.value) == MISSING_IAT_MESSAGE


def test_missing_email_claim_yields_none_email():
    claims = _validated(_claims_without(EMAIL_CLAIM))

    assert claims.email is None


def test_unknown_kid_triggers_a_refetch_and_succeeds_once_the_key_is_present():
    original, rotated = new_signing_key(), new_signing_key()
    fetcher = FakeFetcher(published(original))
    validator = JwtValidator(AUTHORITY, fetch_json=fetcher)
    validator.validate(original.sign(_claims()))
    fetcher.answers[JWKS_URL] = published(original, rotated)
    fetcher.urls.clear()

    claims = validator.validate(rotated.sign(_claims()))

    assert claims.sub == SUB
    assert fetcher.urls == [DISCOVERY_URL, JWKS_URL]


def test_unknown_kid_still_rejected_after_refetch_if_truly_absent():
    fetcher = FakeFetcher(published(new_signing_key()))
    unpublished = new_signing_key()

    with pytest.raises(TokenError) as refused:
        _validate_through(fetcher, unpublished)

    assert isinstance(refused.value.__cause__, InvalidKeyIdError)
    assert fetcher.urls == [DISCOVERY_URL, JWKS_URL, DISCOVERY_URL, JWKS_URL]


def _identity_answered_with_its_own_500() -> Exception:
    return urllib.error.HTTPError(DISCOVERY_URL, HTTPStatus.INTERNAL_SERVER_ERROR, lowercase_token(), {}, None)


def _identity_was_unreachable() -> Exception:
    return urllib.error.URLError(lowercase_token())


def _the_fetch_timed_out() -> Exception:
    return TimeoutError(lowercase_token())


def _identity_answered_with_something_that_is_not_json() -> Exception:
    return json.JSONDecodeError(lowercase_token(), lowercase_token(), new_positive_count())


@pytest.mark.parametrize(
    "failure",
    [
        _identity_answered_with_its_own_500,
        _identity_was_unreachable,
        _the_fetch_timed_out,
        _identity_answered_with_something_that_is_not_json,
    ],
    ids=lambda failure: failure.__name__,
)
def test_a_failed_discovery_fetch_is_an_authority_outage_not_a_bad_token(failure: Callable[[], Exception]):
    fetcher, key = FailingFetcher(failure()), new_signing_key()

    with pytest.raises(AuthorityUnavailableError) as refused:
        _validate_through(fetcher, key)

    assert str(refused.value) == AUTHORITY_UNAVAILABLE_DETAIL


def test_a_discovery_document_carrying_no_jwks_uri_is_an_authority_outage():
    key = new_signing_key()
    fetcher = FakeFetcher(published(key))
    del fetcher.answers[DISCOVERY_URL][JWKS_URI_KEY]

    with pytest.raises(AuthorityUnavailableError) as refused:
        _validate_through(fetcher, key)

    assert isinstance(refused.value.__cause__, KeyError)


def test_a_jwks_joserfc_cannot_import_is_an_authority_outage_though_no_fetch_failed():
    fetcher, key = FakeFetcher(unimportable_key_set()), new_signing_key()

    with pytest.raises(AuthorityUnavailableError) as refused:
        _validate_through(fetcher, key)

    assert isinstance(refused.value.__cause__, JoseError)
    assert fetcher.urls == [DISCOVERY_URL, JWKS_URL]


def test_an_outage_during_the_kid_refetch_is_an_authority_outage_not_an_unverifiable_token():
    original, rotated = new_signing_key(), new_signing_key()
    fetcher = KeySetRefetchFails(published(original), _identity_was_unreachable())
    validator = JwtValidator(AUTHORITY, fetch_json=fetcher)
    validator.validate(original.sign(_claims()))
    token_with_a_kid_the_cache_predates = rotated.sign(_claims())

    with pytest.raises(AuthorityUnavailableError) as refused:
        validator.validate(token_with_a_kid_the_cache_predates)

    assert refused.value.__cause__ is fetcher.failure


def test_an_authority_outage_is_not_a_token_error_and_not_a_jose_error():
    assert not issubclass(AuthorityUnavailableError, TokenError)
    assert not issubclass(AuthorityUnavailableError, JoseError)
    assert not issubclass(TokenError, AuthorityUnavailableError)
