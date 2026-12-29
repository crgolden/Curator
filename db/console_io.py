from __future__ import annotations

import sys


def show(line: str) -> None:
    print(line)


def warn(line: str) -> None:
    print(line, file=sys.stderr)
