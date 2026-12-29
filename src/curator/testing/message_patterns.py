from __future__ import annotations

import re
from typing import Final

WHOLE_MESSAGE: Final = "^{}$"


def exactly(message: str) -> str:
    return WHOLE_MESSAGE.format(re.escape(message))
