from __future__ import annotations

import sys


def write_error(line: str) -> None:
    print(line, file=sys.stderr)
