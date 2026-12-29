from __future__ import annotations

import base64
import os

import pytest
from cryptography.hazmat.primitives.ciphers.aead import AESGCM

from curator.persistence.config import ConfigError
from curator.persistence.crypto import (
    AUTHENTICATION_FAILED_MESSAGE,
    BASE64_PADDING,
    INVALID_KEY_MESSAGE,
    KEY_SIZE_BYTES,
    KEY_SIZE_MESSAGE,
    MISSING_KEY_MESSAGE,
    NONCE_SIZE_BYTES,
    SCHEME_AES_GCM_V1,
    TOKEN_KEY_ENV,
    TOO_SHORT_MESSAGE,
    UNVERSIONED_OVERHEAD_BYTES,
    VERSIONED_OVERHEAD_BYTES,
    InvalidToken,
    TokenCrypto,
)
from curator.testing.dotenv import BARE_LINE, InMemoryDotenv, MissingDotenv
from curator.testing.dotnet_blobs import (
    DOTNET_KEY,
    DOTNET_PLAINTEXT,
    DOTNET_UNVERSIONED_BLOB_BASE64,
    DOTNET_VERSIONED_BLOB_BASE64,
)
from curator.testing.generated import (
    new_opaque_token,
    new_punctuation_byte_outside_base64,
    new_whitespace_byte,
)
from curator.testing.message_patterns import exactly

NON_COLLIDING_FIRST_NONCE_BYTE = 0
ONE_BIT = 1


def new_secret() -> bytes:
    return new_opaque_token().encode()


def new_raw_key() -> bytes:
    return os.urandom(KEY_SIZE_BYTES)


def to_base64url(raw_key: bytes) -> bytes:
    return base64.urlsafe_b64encode(raw_key)


def key_with_first_character(replacement: int) -> bytes:
    _, *rest = TokenCrypto.generate_key()
    return bytes([replacement, *rest])


def tampered(token: bytes) -> bytes:
    *body, last = token
    return bytes([*body, last ^ ONE_BIT])


def prepend_scheme_byte(scheme: int, unversioned: bytes) -> bytes:
    return bytes([scheme]) + unversioned


def unversioned_token(raw_key: bytes, plaintext: bytes, first_nonce_byte: int) -> bytes:
    _, *rest = os.urandom(NONCE_SIZE_BYTES)
    nonce = bytes([first_nonce_byte, *rest])
    return nonce + AESGCM(raw_key).encrypt(nonce, plaintext, None)


def test_encrypt_decrypt_round_trip():
    crypto = TokenCrypto(TokenCrypto.generate_key())
    plaintext = new_secret()

    encrypted = crypto.encrypt(plaintext)

    assert encrypted != plaintext
    assert crypto.decrypt(encrypted) == plaintext


def test_decrypt_wrong_key_raises_invalid_token():
    encrypted = TokenCrypto(TokenCrypto.generate_key()).encrypt(new_secret())
    other_crypto = TokenCrypto(TokenCrypto.generate_key())

    with pytest.raises(InvalidToken) as refused:
        other_crypto.decrypt(encrypted)

    assert str(refused.value) == AUTHENTICATION_FAILED_MESSAGE


def test_a_key_carrying_whitespace_is_rejected_rather_than_silently_accepted():
    key = key_with_first_character(new_whitespace_byte())

    with pytest.raises(ValueError, match=exactly(INVALID_KEY_MESSAGE)):
        TokenCrypto(key)


def test_a_key_carrying_a_character_outside_base64_is_rejected_rather_than_silently_accepted():
    key = key_with_first_character(new_punctuation_byte_outside_base64())

    with pytest.raises(ValueError, match=exactly(INVALID_KEY_MESSAGE)):
        TokenCrypto(key)


def test_an_unpadded_key_decodes_to_the_same_bytes_the_padded_form_does():
    padded = TokenCrypto.generate_key()
    unpadded = padded.rstrip(BASE64_PADDING)
    plaintext = new_secret()

    assert TokenCrypto(unpadded).decrypt(TokenCrypto(padded).encrypt(plaintext)) == plaintext


def test_a_key_one_character_past_a_multiple_of_four_is_rejected():
    over_padded = TokenCrypto.generate_key() + BASE64_PADDING

    with pytest.raises(ValueError, match=exactly(INVALID_KEY_MESSAGE)):
        TokenCrypto(over_padded)


def test_a_key_that_decodes_to_another_size_is_rejected():
    short_key = to_base64url(os.urandom(NONCE_SIZE_BYTES))

    with pytest.raises(
        ValueError, match=exactly(KEY_SIZE_MESSAGE.format(expected=KEY_SIZE_BYTES, actual=NONCE_SIZE_BYTES))
    ):
        TokenCrypto(short_key)


def test_decrypt_too_short_raises_invalid_token():
    crypto = TokenCrypto(TokenCrypto.generate_key())
    too_short = os.urandom(NONCE_SIZE_BYTES)

    with pytest.raises(InvalidToken) as refused:
        crypto.decrypt(too_short)

    assert str(refused.value) == TOO_SHORT_MESSAGE


def test_decrypt_tampered_unversioned_token_raises_invalid_token():
    raw_key = new_raw_key()
    crypto = TokenCrypto(to_base64url(raw_key))
    token = tampered(unversioned_token(raw_key, new_secret(), NON_COLLIDING_FIRST_NONCE_BYTE))

    with pytest.raises(InvalidToken) as refused:
        crypto.decrypt(token)

    assert str(refused.value) == AUTHENTICATION_FAILED_MESSAGE


def test_decrypt_tampered_versioned_token_raises_invalid_token():
    crypto = TokenCrypto(TokenCrypto.generate_key())
    token = tampered(crypto.encrypt(new_secret()))

    with pytest.raises(InvalidToken) as refused:
        crypto.decrypt(token)

    assert str(refused.value) == AUTHENTICATION_FAILED_MESSAGE


def test_from_config_prefers_explicit_key(monkeypatch):
    explicit_key = TokenCrypto.generate_key()
    monkeypatch.setenv(TOKEN_KEY_ENV, TokenCrypto.generate_key().decode())
    plaintext = new_secret()

    crypto = TokenCrypto.from_config(explicit_key.decode())

    assert TokenCrypto(explicit_key).decrypt(crypto.encrypt(plaintext)) == plaintext


def test_from_config_reads_env_var(monkeypatch):
    key = TokenCrypto.generate_key()
    monkeypatch.setenv(TOKEN_KEY_ENV, key.decode())
    plaintext = new_secret()

    crypto = TokenCrypto.from_config(dotenv_file=MissingDotenv())

    assert TokenCrypto(key).decrypt(crypto.encrypt(plaintext)) == plaintext


def test_from_config_reads_dotenv(monkeypatch):
    monkeypatch.delenv(TOKEN_KEY_ENV, raising=False)
    key = TokenCrypto.generate_key()
    dotenv = InMemoryDotenv(BARE_LINE.format(TOKEN_KEY_ENV, key.decode()))
    plaintext = new_secret()

    crypto = TokenCrypto.from_config(dotenv_file=dotenv)

    assert TokenCrypto(key).decrypt(crypto.encrypt(plaintext)) == plaintext


def test_from_config_missing_raises_config_error(monkeypatch):
    monkeypatch.delenv(TOKEN_KEY_ENV, raising=False)
    dotenv_file = MissingDotenv()

    with pytest.raises(ConfigError) as refused:
        TokenCrypto.from_config(dotenv_file=dotenv_file)

    assert str(refused.value) == MISSING_KEY_MESSAGE.format(name=TOKEN_KEY_ENV)


def test_decrypt_reads_a_versioned_token_when_the_scheme_byte_leads_the_unversioned_framing():
    raw_key = new_raw_key()
    crypto = TokenCrypto(to_base64url(raw_key))
    plaintext = new_secret()

    versioned = prepend_scheme_byte(
        SCHEME_AES_GCM_V1, unversioned_token(raw_key, plaintext, NON_COLLIDING_FIRST_NONCE_BYTE)
    )

    assert crypto.decrypt(versioned) == plaintext


def test_decrypt_still_reads_an_unversioned_token_when_its_first_nonce_byte_collides_with_the_scheme_byte():
    raw_key = new_raw_key()
    crypto = TokenCrypto(to_base64url(raw_key))
    plaintext = new_secret()

    colliding = unversioned_token(raw_key, plaintext, SCHEME_AES_GCM_V1)

    assert crypto.decrypt(colliding) == plaintext


def test_decrypt_still_reads_the_shortest_possible_unversioned_token_that_collides_with_the_scheme_byte():
    raw_key = new_raw_key()
    crypto = TokenCrypto(to_base64url(raw_key))
    nothing = b""

    colliding = unversioned_token(raw_key, nothing, SCHEME_AES_GCM_V1)

    assert len(colliding) == UNVERSIONED_OVERHEAD_BYTES
    assert crypto.decrypt(colliding) == nothing


def test_encrypt_writes_the_versioned_framing_led_by_the_scheme_byte():
    crypto = TokenCrypto(TokenCrypto.generate_key())
    plaintext = new_secret()

    token = crypto.encrypt(plaintext)

    assert len(token) == len(plaintext) + VERSIONED_OVERHEAD_BYTES
    assert token.startswith(bytes([SCHEME_AES_GCM_V1]))


def test_decrypt_reads_an_unversioned_token_encrypted_by_functions_dotnet_token_crypto():
    crypto = TokenCrypto(DOTNET_KEY.encode())

    plaintext = crypto.decrypt(base64.b64decode(DOTNET_UNVERSIONED_BLOB_BASE64))

    assert plaintext.decode() == DOTNET_PLAINTEXT


def test_decrypt_reads_a_versioned_token_encrypted_by_functions_dotnet_token_crypto():
    crypto = TokenCrypto(DOTNET_KEY.encode())

    plaintext = crypto.decrypt(base64.b64decode(DOTNET_VERSIONED_BLOB_BASE64))

    assert plaintext.decode() == DOTNET_PLAINTEXT
