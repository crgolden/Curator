from __future__ import annotations

import ast
import importlib.util
import sys

import elasticsearch
import pytest

import curator.app
import curator.telemetry as telemetry
from curator.testing.generated import lowercase_token
from curator.testing.repository_files import APP_SHIM


def _load_app_shim(monkeypatch: pytest.MonkeyPatch):
    monkeypatch.setattr(curator.app, curator.app.create_app.__name__, lambda: object())
    spec = importlib.util.spec_from_file_location(lowercase_token(), APP_SHIM)
    assert spec is not None
    assert spec.loader is not None
    module = importlib.util.module_from_spec(spec)
    monkeypatch.setitem(sys.modules, spec.name, module)
    spec.loader.exec_module(module)
    return module


def _module_scope_imports() -> set[str]:
    body = ast.parse(APP_SHIM.read_bytes()).body
    modules = {alias.name for node in body if isinstance(node, ast.Import) for alias in node.names}
    return modules | {node.module for node in body if isinstance(node, ast.ImportFrom) and node.module}


def test_bootstrap_failure_reporter_targets_the_same_data_stream_as_runtime_logging(monkeypatch: pytest.MonkeyPatch):
    shim = _load_app_shim(monkeypatch)

    assert shim._ES_DATA_STREAM == telemetry._ES_DATA_STREAM


def test_bootstrap_failure_reporter_names_the_same_service_as_runtime_telemetry(monkeypatch: pytest.MonkeyPatch):
    shim = _load_app_shim(monkeypatch)

    assert shim._SERVICE_NAME == telemetry.SERVICE_NAME_VALUE


def test_shim_does_not_import_curator_or_elasticsearch_at_module_scope():
    imported = _module_scope_imports()

    assert imported
    assert not [name for name in imported if name.startswith((curator.__name__, elasticsearch.__name__))]
