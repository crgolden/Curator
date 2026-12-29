from __future__ import annotations

import base64
import binascii
import os
from typing import Final

from cryptography.exceptions import InvalidTag
from cryptography.hazmat.primitives.ciphers.aead import AESGCM

from curator.persistence.config import ConfigError, DotenvFile, resolve_setting

TOKEN_KEY_ENV: Final = "CURATOR_TOKEN_KEY"
DEFAULT_ENV_NAMES: Final[tuple[str, ...]] = (TOKEN_KEY_ENV,)

SCHEME_AES_GCM_V1: Final = 0x01

KEY_SIZE_BYTES: Final = 32
NONCE_SIZE_BYTES: Final = 12
TAG_SIZE_BYTES: Final = 16
SCHEME_SIZE_BYTES: Final = 1
UNVERSIONED_OVERHEAD_BYTES: Final = NONCE_SIZE_BYTES + TAG_SIZE_BYTES
VERSIONED_OVERHEAD_BYTES: Final = SCHEME_SIZE_BYTES + UNVERSIONED_OVERHEAD_BYTES

KEY_ENCODING: Final = "ascii"
BASE64_PADDING: Final = b"="
BASE64_GROUP_LENGTH: Final = 4
UNDECODABLE_REMAINDER: Final = 1
URL_SAFE_ALTERNATES: Final = b"-_"

INVALID_KEY_MESSAGE: Final = "TokenCrypto key is not valid base64url."
KEY_SIZE_MESSAGE: Final = "TokenCrypto key must decode to {expected} bytes, got {actual}."
TOO_SHORT_MESSAGE: Final = "Token is shorter than a nonce + tag."
AUTHENTICATION_FAILED_MESSAGE: Final = "AES-GCM authentication failed."
MISSING_KEY_MESSAGE: Final = (
    "No token encryption key found. Set {name} as an environment variable or in a .env file. Generate one with: "
    'python -c "from curator.persistence.crypto import TokenCrypto; print(TokenCrypto.generate_key().decode())"'
)


class InvalidToken(Exception):
    pass


class TokenCrypto:
    def __init__(self, key: bytes) -> None:
        if len(key) % BASE64_GROUP_LENGTH == UNDECODABLE_REMAINDER:
            raise ValueError(INVALID_KEY_MESSAGE)

        padded = key + BASE64_PADDING * (-len(key) % BASE64_GROUP_LENGTH)
        try:
            raw_key = base64.b64decode(padded, altchars=URL_SAFE_ALTERNATES, validate=True)
        except binascii.Error as exc:
            raise ValueError(INVALID_KEY_MESSAGE) from exc

        if len(raw_key) != KEY_SIZE_BYTES:
            raise ValueError(KEY_SIZE_MESSAGE.format(expected=KEY_SIZE_BYTES, actual=len(raw_key)))

        self._aesgcm = AESGCM(raw_key)

    def encrypt(self, data: bytes) -> bytes:
        nonce = os.urandom(NONCE_SIZE_BYTES)
        return bytes([SCHEME_AES_GCM_V1]) + nonce + self._aesgcm.encrypt(nonce, data, None)

    def decrypt(self, token: bytes) -> bytes:
        versioned = self._try_decrypt_scheme_aes_gcm_v1(token)
        if versioned is not None:
            return versioned

        if len(token) < UNVERSIONED_OVERHEAD_BYTES:
            raise InvalidToken(TOO_SHORT_MESSAGE)

        try:
            return self._decrypt_nonce_ciphertext_tag(token)
        except InvalidTag as exc:
            raise InvalidToken(AUTHENTICATION_FAILED_MESSAGE) from exc

    def _try_decrypt_scheme_aes_gcm_v1(self, token: bytes) -> bytes | None:
        if len(token) < VERSIONED_OVERHEAD_BYTES or not token.startswith(bytes([SCHEME_AES_GCM_V1])):
            return None

        try:
            return self._decrypt_nonce_ciphertext_tag(token[SCHEME_SIZE_BYTES:])
        except InvalidTag:
            return None

    def _decrypt_nonce_ciphertext_tag(self, framed: bytes) -> bytes:
        nonce, ciphertext = framed[:NONCE_SIZE_BYTES], framed[NONCE_SIZE_BYTES:]
        return self._aesgcm.decrypt(nonce, ciphertext, None)

    @classmethod
    def generate_key(cls) -> bytes:
        return base64.urlsafe_b64encode(os.urandom(KEY_SIZE_BYTES))

    @classmethod
    def from_config(
        cls,
        explicit_key: str | bytes | None = None,
        *,
        dotenv_file: DotenvFile | None = None,
    ) -> TokenCrypto:
        explicit = explicit_key.decode(KEY_ENCODING) if isinstance(explicit_key, bytes) else explicit_key
        value = resolve_setting(explicit, env_names=DEFAULT_ENV_NAMES, dotenv_file=dotenv_file)
        if value:
            return cls(value.encode(KEY_ENCODING))

        raise ConfigError(MISSING_KEY_MESSAGE.format(name=TOKEN_KEY_ENV))
