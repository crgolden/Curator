from __future__ import annotations

from curator.persistence.config import read_dotenv, resolve_setting
from curator.testing.dotenv import (
    BARE_LINE,
    BLANK_LINE,
    DOUBLE_QUOTED_LINE,
    SINGLE_QUOTED_LINE,
    InMemoryDotenv,
    MissingDotenv,
    new_comment_line,
    new_line_without_assignment,
)
from curator.testing.generated import lowercase_token, new_env_var_name


def test_read_dotenv_missing_file_returns_empty():
    assert read_dotenv(MissingDotenv()) == {}


def test_read_dotenv_skips_blanks_and_comments():
    first_key, first_value = new_env_var_name(), lowercase_token()
    second_key, second_value = new_env_var_name(), lowercase_token()

    dotenv = InMemoryDotenv(
        BLANK_LINE,
        new_comment_line(),
        BARE_LINE.format(first_key, first_value),
        BLANK_LINE,
        new_comment_line(),
        BARE_LINE.format(second_key, second_value),
    )

    assert read_dotenv(dotenv) == {first_key: first_value, second_key: second_value}


def test_read_dotenv_strips_optional_quotes():
    double_key, double_value = new_env_var_name(), lowercase_token()
    single_key, single_value = new_env_var_name(), lowercase_token()
    bare_key, bare_value = new_env_var_name(), lowercase_token()

    dotenv = InMemoryDotenv(
        DOUBLE_QUOTED_LINE.format(double_key, double_value),
        SINGLE_QUOTED_LINE.format(single_key, single_value),
        BARE_LINE.format(bare_key, bare_value),
    )

    assert read_dotenv(dotenv) == {double_key: double_value, single_key: single_value, bare_key: bare_value}


def test_read_dotenv_ignores_lines_without_equals():
    key, value = new_env_var_name(), lowercase_token()

    dotenv = InMemoryDotenv(new_line_without_assignment(), BARE_LINE.format(key, value))

    assert read_dotenv(dotenv) == {key: value}


def test_resolve_setting_prefers_explicit(monkeypatch):
    name = new_env_var_name()
    explicit = lowercase_token()
    monkeypatch.setenv(name, lowercase_token())
    assert resolve_setting(explicit, env_names=(name,)) == explicit


def test_resolve_setting_env_wins_over_dotenv(monkeypatch):
    name = new_env_var_name()
    from_env = lowercase_token()
    monkeypatch.setenv(name, from_env)
    dotenv = InMemoryDotenv(BARE_LINE.format(name, lowercase_token()))
    assert resolve_setting(None, env_names=(name,), dotenv_file=dotenv) == from_env


def test_resolve_setting_reads_dotenv_when_env_absent(monkeypatch):
    name = new_env_var_name()
    from_dotenv = lowercase_token()
    monkeypatch.delenv(name, raising=False)
    dotenv = InMemoryDotenv(BARE_LINE.format(name, from_dotenv))
    assert resolve_setting(None, env_names=(name,), dotenv_file=dotenv) == from_dotenv


def test_resolve_setting_tries_multiple_env_names_in_order(monkeypatch):
    first_name = new_env_var_name()
    second_name = new_env_var_name()
    second_value = lowercase_token()
    monkeypatch.delenv(first_name, raising=False)
    monkeypatch.setenv(second_name, second_value)
    assert resolve_setting(None, env_names=(first_name, second_name)) == second_value


def test_resolve_setting_returns_none_when_nothing_found(monkeypatch):
    name = new_env_var_name()
    monkeypatch.delenv(name, raising=False)
    assert resolve_setting(None, env_names=(name,), dotenv_file=MissingDotenv()) is None
