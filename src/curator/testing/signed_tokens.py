from __future__ import annotations

from dataclasses import dataclass
from typing import Any, Final

from joserfc import jwt
from joserfc.jwk import KeyParameters, KeySet, RSAKey

from curator.testing.generated import lowercase_token
from curator.token_validation import SIGNING_ALGORITHM

KEY_SIZE_BITS: Final = 2048
KEYS_FIELD: Final = "keys"
KEY_TYPE_FIELD: Final = "kty"
KEY_ID_FIELD: Final = "kid"
ALGORITHM_FIELD: Final = "alg"
USE_FIELD: Final = "use"
SIGNATURE_USE: Final = "sig"


@dataclass(frozen=True)
class SigningKey:
    kid: str
    key: RSAKey

    def sign(self, claims: dict[str, Any]) -> str:
        return jwt.encode({ALGORITHM_FIELD: SIGNING_ALGORITHM, KEY_ID_FIELD: self.kid}, claims, self.key)


def new_signing_key(kid: str | None = None) -> SigningKey:
    key_id = kid or lowercase_token()
    parameters: KeyParameters = {KEY_ID_FIELD: key_id, USE_FIELD: SIGNATURE_USE, ALGORITHM_FIELD: SIGNING_ALGORITHM}
    return SigningKey(key_id, RSAKey.generate_key(KEY_SIZE_BITS, parameters, private=True))


def published(*signing_keys: SigningKey) -> dict[str, Any]:
    return dict(KeySet([signing_key.key for signing_key in signing_keys]).as_dict(private=False))


def unimportable_key_set() -> dict[str, Any]:
    return {KEYS_FIELD: [{KEY_TYPE_FIELD: lowercase_token()}]}
