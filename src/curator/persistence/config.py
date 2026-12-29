from __future__ import annotations

import os
from pathlib import Path
from typing import Final, Protocol

DOTENV_FILE: Final = ".env"
DOTENV_ENCODING: Final = "utf-8"
DOTENV_COMMENT: Final = "#"
DOTENV_ASSIGNMENT: Final = "="
DOUBLE_QUOTE: Final = '"'
SINGLE_QUOTE: Final = "'"


class DotenvFile(Protocol):
    def is_file(self) -> bool: ...

    def read_text(self, encoding: str) -> str: ...


class ConfigError(Exception):
    def __init__(self, message: str, setting: str | None = None) -> None:
        super().__init__(message)
        self.setting = setting


def read_dotenv(file: DotenvFile) -> dict[str, str]:
    if not file.is_file():
        return {}

    result: dict[str, str] = {}
    for raw_line in file.read_text(encoding=DOTENV_ENCODING).splitlines():
        line = raw_line.strip()
        if line.startswith(DOTENV_COMMENT) or DOTENV_ASSIGNMENT not in line:
            continue
        key, _, value = line.partition(DOTENV_ASSIGNMENT)
        result[key.strip()] = value.strip().strip(DOUBLE_QUOTE).strip(SINGLE_QUOTE)
    return result


def resolve_setting(
    explicit: str | None,
    *,
    env_names: tuple[str, ...],
    dotenv_file: DotenvFile | None = None,
) -> str | None:
    if explicit:
        return explicit

    for env_name in env_names:
        value = os.environ.get(env_name)
        if value:
            return value

    dotenv = read_dotenv(dotenv_file or Path.cwd() / DOTENV_FILE)
    for env_name in env_names:
        if dotenv.get(env_name):
            return dotenv[env_name]

    return None
