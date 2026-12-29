import base64
import contextlib
import json
import os
import sys
import traceback
import urllib.error
import urllib.request
from datetime import UTC, datetime
from http import HTTPMethod

_SOURCE_FOLDER = "src"

sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), _SOURCE_FOLDER))

_ES_DATA_STREAM = "logs-app-curator"
_SERVICE_NAME = "crgolden-curator"
_ES_NODE_SETTING = "ElasticsearchNode"
_ES_USERNAME_SETTING = "ElasticsearchUsername"
_ES_PASSWORD_SETTING = "ElasticsearchPassword"
_ES_CREATE_URL = "{node}/{data_stream}/_doc?op_type=create&require_data_stream=true"
_ES_TIMEOUT_SECONDS = 5
_TIMESTAMP_FIELD = "@timestamp"
_STACK_TRACE_FIELD = "error.stack_trace"
_BOOTSTRAP_FAILURE = {
    "message": "Bootstrap failed before create_app() returned",
    "log.level": "Fatal",
    "service.name": _SERVICE_NAME,
    "logger.name": "app.bootstrap",
}
_AUTHORIZATION_HEADER = "Authorization"
_BASIC_CREDENTIALS = "Basic {encoded}"
_JSON_HEADERS = {"Content-Type": "application/json"}


def _report_bootstrap_failure(exc: BaseException) -> None:
    node = os.environ.get(_ES_NODE_SETTING)
    username = os.environ.get(_ES_USERNAME_SETTING)
    password = os.environ.get(_ES_PASSWORD_SETTING)
    if not (node and username and password):
        return

    doc = {
        **_BOOTSTRAP_FAILURE,
        _TIMESTAMP_FIELD: datetime.now(UTC).isoformat(),
        _STACK_TRACE_FIELD: "".join(traceback.format_exception(exc)),
    }
    body = json.dumps(doc).encode()
    auth = base64.b64encode(f"{username}:{password}".encode()).decode()
    request = urllib.request.Request(
        _ES_CREATE_URL.format(node=node.rstrip("/"), data_stream=_ES_DATA_STREAM),
        data=body,
        method=HTTPMethod.POST,
        headers={**_JSON_HEADERS, _AUTHORIZATION_HEADER: _BASIC_CREDENTIALS.format(encoded=auth)},
    )
    with contextlib.suppress(urllib.error.URLError, OSError, ValueError):
        urllib.request.urlopen(request, timeout=_ES_TIMEOUT_SECONDS)


try:
    from curator.app import create_app

    app = create_app()
except BaseException as exc:
    _report_bootstrap_failure(exc)
    raise
