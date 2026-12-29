from __future__ import annotations

import json
from typing import Final

NPSSO_KEY: Final = "npsso"
MALFORMED_NPSSO_MESSAGE: Final = "Malformed JSON passed as npsso input."
MISSING_NPSSO_MESSAGE: Final = 'Input JSON is missing a non-empty "npsso" key.'


class NpssoError(Exception):
    pass


def parse_npsso(value: str) -> str:
    stripped = value.strip()
    if "{" not in stripped and "}" not in stripped:
        return stripped

    try:
        data = json.loads(stripped)
    except json.JSONDecodeError as exc:
        raise NpssoError(MALFORMED_NPSSO_MESSAGE) from exc

    token = data.get(NPSSO_KEY)
    if not isinstance(token, str) or not token:
        raise NpssoError(MISSING_NPSSO_MESSAGE)
    return token
