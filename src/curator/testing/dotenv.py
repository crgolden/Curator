from __future__ import annotations

from typing import Final

from curator.testing.generated import lowercase_token

BARE_LINE: Final = "{}={}\n"
DOUBLE_QUOTED_LINE: Final = '{}="{}"\n'
SINGLE_QUOTED_LINE: Final = "{}='{}'\n"
COMMENT_LINE: Final = "# {}\n"
BLANK_LINE: Final = "\n"
LINE_WITHOUT_ASSIGNMENT: Final = "{}\n"


def new_comment_line() -> str:
    return COMMENT_LINE.format(lowercase_token())


def new_line_without_assignment() -> str:
    return LINE_WITHOUT_ASSIGNMENT.format(lowercase_token())


class InMemoryDotenv:
    def __init__(self, *lines: str) -> None:
        self._lines = lines

    def is_file(self) -> bool:
        return True

    def read_text(self, encoding: str) -> str:
        return "".join(self._lines).encode(encoding).decode(encoding)


class MissingDotenv:
    def is_file(self) -> bool:
        return False

    def read_text(self, encoding: str) -> str:
        raise FileNotFoundError(encoding)
