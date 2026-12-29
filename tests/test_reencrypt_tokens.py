from __future__ import annotations

import importlib.util
import sys

import pytest
from cryptography.fernet import Fernet

from curator.persistence.crypto import SCHEME_AES_GCM_V1, TokenCrypto
from curator.testing.generated import new_opaque_token
from curator.testing.repository_files import REENCRYPT_TOKENS

_SPEC = importlib.util.spec_from_file_location(REENCRYPT_TOKENS.stem, REENCRYPT_TOKENS)
assert _SPEC is not None
assert _SPEC.loader is not None
reencrypt_tokens = importlib.util.module_from_spec(_SPEC)
sys.modules[REENCRYPT_TOKENS.stem] = reencrypt_tokens
_SPEC.loader.exec_module(reencrypt_tokens)

SECRET = new_opaque_token().encode()


@pytest.fixture
def key() -> bytes:
    return TokenCrypto.generate_key()


def test_fernet_blob_is_recovered_so_the_rekey_can_rewrite_it(key: bytes) -> None:
    disposition, plaintext = reencrypt_tokens.classify(Fernet(key).encrypt(SECRET), TokenCrypto(key), Fernet(key))

    assert disposition is reencrypt_tokens.Disposition.REKEY
    assert plaintext == SECRET


def test_rekeyed_blob_decrypts_under_the_new_scheme(key: bytes) -> None:
    crypto = TokenCrypto(key)
    _, plaintext = reencrypt_tokens.classify(Fernet(key).encrypt(SECRET), crypto, Fernet(key))
    assert plaintext is not None

    assert crypto.decrypt(crypto.encrypt(plaintext)) == SECRET


def test_already_migrated_blob_is_left_alone_so_a_rerun_is_a_noop(key: bytes) -> None:
    crypto = TokenCrypto(key)

    disposition, plaintext = reencrypt_tokens.classify(crypto.encrypt(SECRET), crypto, Fernet(key))

    assert disposition is reencrypt_tokens.Disposition.ALREADY_AES
    assert plaintext is None


def test_scheme_byte_led_blob_is_left_alone_rather_than_failing_the_deploy(key: bytes) -> None:
    crypto = TokenCrypto(key)
    versioned = crypto.encrypt(SECRET)

    disposition, plaintext = reencrypt_tokens.classify(versioned, crypto, Fernet(key))

    assert versioned[0] == SCHEME_AES_GCM_V1
    assert disposition is reencrypt_tokens.Disposition.ALREADY_AES
    assert plaintext is None


def test_blob_written_under_a_different_key_is_reported_not_dropped(key: bytes) -> None:
    foreign = Fernet(TokenCrypto.generate_key()).encrypt(SECRET)

    disposition, plaintext = reencrypt_tokens.classify(foreign, TokenCrypto(key), Fernet(key))

    assert disposition is reencrypt_tokens.Disposition.UNREADABLE
    assert plaintext is None


def test_empty_blob_is_not_mistaken_for_corruption(key: bytes) -> None:
    disposition, plaintext = reencrypt_tokens.classify(b"", TokenCrypto(key), Fernet(key))

    assert disposition is reencrypt_tokens.Disposition.EMPTY
    assert plaintext is None
