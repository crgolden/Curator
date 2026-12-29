from __future__ import annotations

import logging
import os
import re
import sys
from dataclasses import replace
from datetime import datetime
from typing import Any, ClassVar, NamedTuple
from uuid import uuid4

import httpx
import pytest
from fastapi.testclient import TestClient
from opentelemetry import metrics, trace
from opentelemetry.sdk.trace import TracerProvider
from opentelemetry.sdk.trace.export import SimpleSpanProcessor
from opentelemetry.sdk.trace.export.in_memory_span_exporter import InMemorySpanExporter

import curator.telemetry as telemetry
from curator import telemetry_io
from curator.app import HEALTH_PATH, HEALTHY_BODY, create_app
from curator.caller_trace import name_address
from curator.enrichment import rawg_client
from curator.persistence.crypto import TokenCrypto
from curator.settings import Settings
from curator.testing.generated import (
    lowercase_token,
    new_database_url,
    new_endpoint_url,
    new_opaque_token,
    new_port,
    new_positive_count,
    new_sha256_hash,
    new_url_on_host,
)
from curator.testing.outside_values import (
    FLEET_LEVEL_NAMES,
    GRPC_EXPORT_TIMEOUT_SECONDS,
    ONE_ARGUMENT_FORMAT,
    SDK_METRIC_EXPORT_INTERVAL_MILLIS,
)
from test_routes import FakeAgentFactory, FakeRepository, FakeTokenValidator

_ALLOY_ENDPOINT = f"{new_endpoint_url()}:{new_port()}"

_SETTINGS_NO_TELEMETRY = Settings(
    oidc_authority=new_endpoint_url(),
    token_key=new_opaque_token(),
    database_url=new_database_url(),
    store_graphql_endpoint=new_endpoint_url(),
    store_query_hashes=(new_sha256_hash(),),
)

_SETTINGS_WITH_TELEMETRY = Settings(
    oidc_authority=new_endpoint_url(),
    token_key=new_opaque_token(),
    database_url=new_database_url(),
    store_graphql_endpoint=new_endpoint_url(),
    store_query_hashes=(new_sha256_hash(),),
    alloy_endpoint=_ALLOY_ENDPOINT,
)


def _record(*, name=None, level=logging.INFO, message=None, args=(), exc_info=None):
    return logging.LogRecord(
        name=name or lowercase_token(),
        level=level,
        pathname=__file__,
        lineno=new_positive_count(),
        msg=message or lowercase_token(),
        args=args,
        exc_info=exc_info,
    )


class _FakeExporter:
    timeouts: ClassVar[list[float]] = []

    def __init__(self, *, endpoint, timeout):
        type(self).timeouts.append(timeout)


class _FakeSpanProcessor:
    def __init__(self, exporter):
        self.exporter = exporter


class _FakeTracerProvider:
    instances: ClassVar[list[Any]] = []
    last_processors: ClassVar[list[Any]] = []

    def __init__(self, **kwargs):
        type(self).instances.append(self)
        self.processors: list[Any] = []
        type(self).last_processors = self.processors

    def add_span_processor(self, processor):
        self.processors.append(processor)


class _FakeMetricReader:
    intervals: ClassVar[list[int]] = []

    def __init__(self, exporter, *, export_interval_millis):
        type(self).intervals.append(export_interval_millis)


class _FakeMeterProvider:
    instances: ClassVar[list[Any]] = []

    def __init__(self, **kwargs):
        type(self).instances.append(self)


class _FakeInstrumentor:
    instrumented: ClassVar[list[Any]] = []

    def __init__(self):
        self.is_instrumented_by_opentelemetry = False

    def instrument(self, **kwargs):
        type(self).instrumented.append(self)
        self.is_instrumented_by_opentelemetry = True


class _FakeTraceNamespace:
    def __init__(self):
        self.tracer_providers = []

    def set_tracer_provider(self, provider):
        self.tracer_providers.append(provider)

    def get_tracer_provider(self):
        return self.tracer_providers[-1]


class _FakeMetricsNamespace:
    def __init__(self):
        self.meter_providers = []

    def get_meter_provider(self):
        return self.meter_providers[-1]

    def set_meter_provider(self, provider):
        self.meter_providers.append(provider)


class _FakeNamespaces(NamedTuple):
    trace: _FakeTraceNamespace
    metrics: _FakeMetricsNamespace


class _FakeFastAPIInstrumentor:
    calls: ClassVar[list] = []

    @staticmethod
    def instrument_app(app, *, excluded_urls, server_request_hook):
        _FakeFastAPIInstrumentor.calls.append((app, excluded_urls, server_request_hook))


def _patch_otlp_collaborators(monkeypatch) -> _FakeNamespaces:
    namespaces = _FakeNamespaces(_FakeTraceNamespace(), _FakeMetricsNamespace())
    monkeypatch.setattr(telemetry, "TracerProvider", _FakeTracerProvider)
    monkeypatch.setattr(telemetry, "MeterProvider", _FakeMeterProvider)
    monkeypatch.setattr(telemetry, "OTLPSpanExporter", _FakeExporter)
    monkeypatch.setattr(telemetry, "OTLPMetricExporter", _FakeExporter)
    monkeypatch.setattr(telemetry, "BatchSpanProcessor", _FakeSpanProcessor)
    monkeypatch.setattr(telemetry, "PeriodicExportingMetricReader", _FakeMetricReader)
    monkeypatch.setattr(telemetry, "PsycopgInstrumentor", _FakeInstrumentor)
    monkeypatch.setattr(telemetry, "HTTPXClientInstrumentor", _FakeInstrumentor)
    monkeypatch.setattr(telemetry, "trace", namespaces.trace)
    monkeypatch.setattr(telemetry, "metrics", namespaces.metrics)
    monkeypatch.setattr(telemetry, "_otel_configured", False)
    _FakeTracerProvider.instances = []
    _FakeMeterProvider.instances = []
    _FakeInstrumentor.instrumented = []
    _FakeMetricReader.intervals = []
    _FakeExporter.timeouts = []
    return namespaces


def test_configure_telemetry_is_a_noop_when_settings_absent(monkeypatch):
    monkeypatch.setattr(telemetry, "_otel_configured", False)
    monkeypatch.setattr(telemetry, "_es_logging_configured", False)

    telemetry.configure_telemetry(app=object(), settings=_SETTINGS_NO_TELEMETRY)
    telemetry.configure_telemetry(app=object(), settings=_SETTINGS_NO_TELEMETRY)

    assert telemetry._otel_configured is False
    assert telemetry._es_logging_configured is False


def test_configure_telemetry_lets_a_failing_otlp_leg_stop_startup(monkeypatch):
    monkeypatch.setattr(telemetry, "_otel_configured", False)
    monkeypatch.setattr(telemetry, "_es_logging_configured", False)
    failure = RuntimeError(str(uuid4()))

    def _boom(*args, **kwargs):
        raise failure

    monkeypatch.setattr(telemetry, "_configure_tracing_and_metrics", _boom)

    with pytest.raises(RuntimeError) as raised:
        telemetry.configure_telemetry(app=object(), settings=_SETTINGS_NO_TELEMETRY)

    assert raised.value is failure


def test_configure_telemetry_lets_a_failing_elasticsearch_leg_stop_startup(monkeypatch):
    monkeypatch.setattr(telemetry, "_otel_configured", False)
    monkeypatch.setattr(telemetry, "_es_logging_configured", False)
    failure = RuntimeError(str(uuid4()))

    def _boom(*args, **kwargs):
        raise failure

    monkeypatch.setattr(telemetry, "_configure_elasticsearch_logging", _boom)

    with pytest.raises(RuntimeError) as raised:
        telemetry.configure_telemetry(app=object(), settings=_SETTINGS_NO_TELEMETRY)

    assert raised.value is failure


def test_register_otlp_providers_registers_exactly_once_across_repeated_calls(monkeypatch):
    _patch_otlp_collaborators(monkeypatch)

    telemetry._register_otlp_providers(_ALLOY_ENDPOINT)
    telemetry._register_otlp_providers(_ALLOY_ENDPOINT)

    [_only_tracer_provider] = _FakeTracerProvider.instances
    [_only_meter_provider] = _FakeMeterProvider.instances
    [_psycopg_instrumentor, _httpx_instrumentor] = _FakeInstrumentor.instrumented


def test_register_otlp_providers_shortens_the_metric_export_interval(monkeypatch):
    _patch_otlp_collaborators(monkeypatch)

    telemetry._register_otlp_providers(_ALLOY_ENDPOINT)

    assert _FakeMetricReader.intervals == [telemetry._METRIC_EXPORT_INTERVAL_MILLIS]
    assert telemetry._METRIC_EXPORT_INTERVAL_MILLIS < SDK_METRIC_EXPORT_INTERVAL_MILLIS


def test_register_otlp_providers_gives_both_exporters_a_timeout_longer_than_the_grpc_default(monkeypatch):
    _patch_otlp_collaborators(monkeypatch)

    telemetry._register_otlp_providers(_ALLOY_ENDPOINT)

    [span_timeout, metric_timeout] = _FakeExporter.timeouts
    assert span_timeout == metric_timeout == telemetry._EXPORT_TIMEOUT_SECONDS
    assert telemetry._EXPORT_TIMEOUT_SECONDS > GRPC_EXPORT_TIMEOUT_SECONDS


def test_configure_elasticsearch_logging_keeps_otlp_exporter_failures_out_of_elasticsearch(monkeypatch):
    _patch_es_collaborators(monkeypatch)
    settings = _settings_with_es()
    root_logger = logging.getLogger()
    monkeypatch.setattr(root_logger, "handlers", list(root_logger.handlers))

    telemetry._configure_elasticsearch_logging(settings)
    queue_handler = root_logger.handlers[-1]

    exporter_record = _record(name=telemetry._OTLP_EXPORTER_LOGGER, level=logging.ERROR)
    application_record = _record(level=logging.ERROR)

    assert not queue_handler.filter(exporter_record)
    assert queue_handler.filter(application_record)


def test_shutdown_telemetry_is_a_noop_when_never_configured(monkeypatch):
    monkeypatch.setattr(telemetry, "_otel_configured", False)
    tracer_provider_before = trace.get_tracer_provider()
    meter_provider_before = metrics.get_meter_provider()

    telemetry.shutdown_telemetry()

    assert trace.get_tracer_provider() is tracer_provider_before
    assert metrics.get_meter_provider() is meter_provider_before


def test_shutdown_telemetry_shuts_down_both_providers_when_configured(monkeypatch):
    namespaces = _patch_otlp_collaborators(monkeypatch)
    telemetry._register_otlp_providers(_ALLOY_ENDPOINT)

    shutdown_calls: list[str] = []

    class _ShutdownTracerProvider:
        def shutdown(self):
            shutdown_calls.append(type(self).__name__)

    class _ShutdownMeterProvider:
        def shutdown(self):
            shutdown_calls.append(type(self).__name__)

    namespaces.trace.set_tracer_provider(_ShutdownTracerProvider())
    namespaces.metrics.set_meter_provider(_ShutdownMeterProvider())

    telemetry.shutdown_telemetry()

    assert shutdown_calls == [_ShutdownTracerProvider.__name__, _ShutdownMeterProvider.__name__]


def test_shutdown_telemetry_swallows_a_failing_provider_shutdown(monkeypatch):
    namespaces = _patch_otlp_collaborators(monkeypatch)
    telemetry._register_otlp_providers(_ALLOY_ENDPOINT)

    failure = lowercase_token()

    class _BoomProvider:
        def shutdown(self):
            raise RuntimeError(failure)

    namespaces.trace.set_tracer_provider(_BoomProvider())
    namespaces.metrics.set_meter_provider(_BoomProvider())

    telemetry.shutdown_telemetry()


def test_configure_tracing_and_metrics_noop_when_alloy_endpoint_absent(monkeypatch):
    _patch_otlp_collaborators(monkeypatch)

    telemetry._configure_tracing_and_metrics(app=object(), settings=_SETTINGS_NO_TELEMETRY)

    assert _FakeTracerProvider.instances == []
    assert _FakeMeterProvider.instances == []
    assert telemetry._otel_configured is False


def test_configure_tracing_and_metrics_selects_the_stable_http_and_database_semconv(monkeypatch):
    monkeypatch.delenv(telemetry._SEMCONV_STABILITY_OPT_IN_ENV, raising=False)
    monkeypatch.setattr(telemetry, "_register_otlp_providers", lambda endpoint: None)
    monkeypatch.setattr(telemetry, "_instrument_app", lambda app: None)

    telemetry._configure_tracing_and_metrics(app=object(), settings=_SETTINGS_WITH_TELEMETRY)

    assert os.environ[telemetry._SEMCONV_STABILITY_OPT_IN_ENV] == telemetry._SEMCONV_STABILITY_OPT_IN


def test_the_semconv_opt_in_is_the_stable_http_and_database_conventions():
    assert telemetry._SEMCONV_STABILITY_OPT_IN == "http,database"


def test_configure_tracing_and_metrics_selects_the_semconv_before_anything_is_instrumented(monkeypatch):
    monkeypatch.delenv(telemetry._SEMCONV_STABILITY_OPT_IN_ENV, raising=False)
    seen: list[str | None] = []

    def record(_):
        seen.append(os.environ.get(telemetry._SEMCONV_STABILITY_OPT_IN_ENV))

    monkeypatch.setattr(telemetry, "_register_otlp_providers", record)
    monkeypatch.setattr(telemetry, "_instrument_app", record)

    telemetry._configure_tracing_and_metrics(app=object(), settings=_SETTINGS_WITH_TELEMETRY)

    assert seen == [telemetry._SEMCONV_STABILITY_OPT_IN, telemetry._SEMCONV_STABILITY_OPT_IN]


def test_configure_tracing_and_metrics_leaves_an_explicit_semconv_value_alone(monkeypatch):
    explicit_opt_in = lowercase_token()
    monkeypatch.setenv(telemetry._SEMCONV_STABILITY_OPT_IN_ENV, explicit_opt_in)
    monkeypatch.setattr(telemetry, "_register_otlp_providers", lambda endpoint: None)
    monkeypatch.setattr(telemetry, "_instrument_app", lambda app: None)

    telemetry._configure_tracing_and_metrics(app=object(), settings=_SETTINGS_WITH_TELEMETRY)

    assert os.environ[telemetry._SEMCONV_STABILITY_OPT_IN_ENV] == explicit_opt_in


def test_configure_tracing_and_metrics_does_not_select_a_semconv_when_telemetry_is_off(monkeypatch):
    monkeypatch.delenv(telemetry._SEMCONV_STABILITY_OPT_IN_ENV, raising=False)

    telemetry._configure_tracing_and_metrics(app=object(), settings=_SETTINGS_NO_TELEMETRY)

    assert telemetry._SEMCONV_STABILITY_OPT_IN_ENV not in os.environ


def test_instrument_app_excludes_health_from_tracing_and_records_the_callers_address(monkeypatch):
    monkeypatch.setattr(telemetry, "FastAPIInstrumentor", _FakeFastAPIInstrumentor)
    monkeypatch.setattr(_FakeFastAPIInstrumentor, "calls", [])
    app = object()

    telemetry._instrument_app(app)

    assert _FakeFastAPIInstrumentor.calls == [(app, telemetry._HEALTH_EXCLUDED_URLS, name_address)]


class _IndexCall(NamedTuple):
    data_stream: str
    document: dict[str, Any]
    op_type: str | None
    require_data_stream: bool | None


class _FakeElasticsearchClient:
    instances: ClassVar[list[Any]] = []

    def __init__(self, *args, **kwargs):
        type(self).instances.append(self)
        self.args = args
        self.kwargs = kwargs
        self.index_calls: list[_IndexCall] = []

    def index(self, *, index, document, op_type=None, require_data_stream=None):
        self.index_calls.append(_IndexCall(index, document, op_type, require_data_stream))


class _FakeQueueListener:
    started: ClassVar[list[Any]] = []

    def __init__(self, queue, *handlers, **kwargs):
        self.queue = queue
        self.handlers = handlers

    def start(self):
        type(self).started.append(self)


def _patch_es_collaborators(monkeypatch):
    monkeypatch.setattr(telemetry, "Elasticsearch", _FakeElasticsearchClient)
    monkeypatch.setattr(telemetry, "QueueListener", _FakeQueueListener)
    monkeypatch.setattr(telemetry, "_es_logging_configured", False)
    _FakeElasticsearchClient.instances = []
    _FakeQueueListener.started = []


def _settings_with_es(**overrides):
    configured = replace(
        _SETTINGS_NO_TELEMETRY,
        elasticsearch_node=f"{new_endpoint_url()}:{new_port()}",
        elasticsearch_username=lowercase_token(),
        elasticsearch_password=new_opaque_token(),
    )
    return replace(configured, **overrides)


def test_configure_elasticsearch_logging_registers_exactly_once_across_repeated_calls(monkeypatch):
    _patch_es_collaborators(monkeypatch)
    settings = _settings_with_es()
    root_logger = logging.getLogger()
    original_handlers = list(root_logger.handlers)
    monkeypatch.setattr(root_logger, "handlers", list(original_handlers))

    telemetry._configure_elasticsearch_logging(settings)
    telemetry._configure_elasticsearch_logging(settings)

    [_only_client] = _FakeElasticsearchClient.instances
    [_only_listener] = _FakeQueueListener.started
    assert len(root_logger.handlers) == len(original_handlers) + 1


def test_configure_elasticsearch_logging_disables_propagation_on_the_es_client_loggers(monkeypatch):
    _patch_es_collaborators(monkeypatch)
    settings = _settings_with_es()
    root_logger = logging.getLogger()
    transport_logger = logging.getLogger(telemetry.ELASTIC_TRANSPORT_LOGGER)
    es_logger = logging.getLogger(telemetry.ELASTICSEARCH_LOGGER)
    monkeypatch.setattr(root_logger, "handlers", list(root_logger.handlers))
    monkeypatch.setattr(transport_logger, "propagate", transport_logger.propagate)
    monkeypatch.setattr(es_logger, "propagate", es_logger.propagate)

    telemetry._configure_elasticsearch_logging(settings)

    assert transport_logger.propagate is False
    assert es_logger.propagate is False


def test_configure_elasticsearch_logging_noop_when_node_absent(monkeypatch):
    _patch_es_collaborators(monkeypatch)
    settings = _settings_with_es(elasticsearch_node=None)

    telemetry._configure_elasticsearch_logging(settings)

    assert _FakeElasticsearchClient.instances == []
    assert telemetry._es_logging_configured is False


def test_configure_elasticsearch_logging_refuses_a_node_without_a_password(monkeypatch):
    _patch_es_collaborators(monkeypatch)
    settings = _settings_with_es(elasticsearch_password=None)

    with pytest.raises(ValueError, match=re.escape(telemetry.ELASTICSEARCH_CREDENTIALS_MISSING)):
        telemetry._configure_elasticsearch_logging(settings)

    assert _FakeElasticsearchClient.instances == []
    assert telemetry._es_logging_configured is False


def test_the_document_fields_are_the_flat_names_the_grafana_logs_dashboard_reads():
    assert telemetry.TIMESTAMP_FIELD == "@timestamp"
    assert telemetry.MESSAGE_FIELD == "message"
    assert telemetry.LOG_LEVEL_FIELD == "log.level"
    assert telemetry.SERVICE_NAME_FIELD == "service.name"
    assert telemetry.LOGGER_NAME_FIELD == "logger.name"
    assert telemetry.STACK_TRACE_FIELD == "error.stack_trace"
    assert telemetry.SERVICE_NAME_VALUE == "crgolden-curator"


def test_format_log_record_produces_flat_log_level_and_service_name():
    logger_name = f"{lowercase_token()}.{lowercase_token()}"
    detail = lowercase_token()
    record = _record(name=logger_name, level=logging.WARNING, message=ONE_ARGUMENT_FORMAT, args=(detail,))

    doc = telemetry.format_log_record(record)

    assert doc[telemetry.MESSAGE_FIELD] == detail
    assert doc[telemetry.LOG_LEVEL_FIELD] == telemetry._LEVEL_NAMES[logging.getLevelName(logging.WARNING)]
    assert doc[telemetry.SERVICE_NAME_FIELD] == telemetry.SERVICE_NAME_VALUE
    assert doc[telemetry.LOGGER_NAME_FIELD] == logger_name
    assert telemetry.STACK_TRACE_FIELD not in doc
    assert set(doc) == {
        telemetry.TIMESTAMP_FIELD,
        telemetry.MESSAGE_FIELD,
        telemetry.LOG_LEVEL_FIELD,
        telemetry.SERVICE_NAME_FIELD,
        telemetry.LOGGER_NAME_FIELD,
    }


def test_format_log_record_timestamp_is_parseable_iso_8601():
    record = _record(level=logging.WARNING)

    doc = telemetry.format_log_record(record)

    assert datetime.fromisoformat(doc[telemetry.TIMESTAMP_FIELD]).tzinfo is not None


def _exc_info_of_raising(exception: Exception):
    try:
        raise exception
    except type(exception):
        return sys.exc_info()


def test_format_log_record_includes_stack_trace_on_exception():
    failure = new_opaque_token()
    record = _record(level=logging.ERROR, exc_info=_exc_info_of_raising(ValueError(failure)))

    doc = telemetry.format_log_record(record)

    assert f"{ValueError.__name__}: {failure}" in doc[telemetry.STACK_TRACE_FIELD]


def test_the_level_names_are_the_fleet_serilog_vocabulary():
    assert telemetry._LEVEL_NAMES == FLEET_LEVEL_NAMES


@pytest.mark.parametrize("level", [logging.DEBUG, logging.INFO, logging.WARNING, logging.ERROR, logging.CRITICAL])
def test_format_log_record_maps_every_python_level_to_the_fleet_vocabulary(level):
    record = _record(level=level)

    assert (
        telemetry.format_log_record(record)[telemetry.LOG_LEVEL_FIELD]
        == telemetry._LEVEL_NAMES[logging.getLevelName(level)]
    )


def test_elasticsearch_log_handler_emits_a_create_write_to_the_data_stream():
    client = _FakeElasticsearchClient()
    message = lowercase_token()

    telemetry._ElasticsearchLogHandler(client).emit(_record(message=message))

    assert telemetry._ES_DATA_STREAM == "logs-app-curator"
    assert telemetry._ES_CREATE_OP_TYPE == "create"
    [call] = client.index_calls
    assert call.data_stream == telemetry._ES_DATA_STREAM
    assert call.op_type == telemetry._ES_CREATE_OP_TYPE
    assert call.require_data_stream is True
    assert call.document[telemetry.MESSAGE_FIELD] == message


class _FailingClient(_FakeElasticsearchClient):
    def __init__(self, failure):
        super().__init__()
        self._failure = failure

    def index(self, **kwargs):
        raise self._failure


@pytest.fixture
def reported(monkeypatch):
    lines: list[str] = []
    monkeypatch.setattr(telemetry_io, "write_error", lines.append)
    return lines


def _shipping_failure(count, failure):
    return telemetry.SHIPPING_FAILED_MESSAGE.format(count=count, kind=type(failure).__name__, error=failure)


def _emit_repeatedly(handler: logging.Handler, record: logging.LogRecord, times: int) -> None:
    for _ in range(times):
        handler.emit(record)


def test_a_shipping_failure_is_counted_and_reported_instead_of_raised(reported):
    failure = RuntimeError(lowercase_token())
    handler = telemetry._ElasticsearchLogHandler(_FailingClient(failure))

    handler.emit(_record())

    assert handler.failure_count == telemetry.FIRST_FAILURE
    assert reported == [_shipping_failure(telemetry.FIRST_FAILURE, failure)]


def test_an_outage_reports_the_first_failure_and_then_one_per_interval(reported):
    failure = RuntimeError(lowercase_token())
    handler = telemetry._ElasticsearchLogHandler(_FailingClient(failure))
    emits = telemetry._ES_FAILURE_REPORT_EVERY

    _emit_repeatedly(handler, _record(), emits)

    assert handler.failure_count == emits
    assert reported == [_shipping_failure(telemetry.FIRST_FAILURE, failure), _shipping_failure(emits, failure)]


def test_an_error_line_reaches_standard_error(capsys):
    line = lowercase_token()

    telemetry_io.write_error(line)

    assert capsys.readouterr().err.splitlines() == [line]


def test_create_app_health_check_unaffected_by_telemetry_wiring(monkeypatch):
    monkeypatch.setattr(telemetry, "_otel_configured", False)
    monkeypatch.setattr(telemetry, "_es_logging_configured", False)

    repository = FakeRepository()
    crypto = TokenCrypto(TokenCrypto.generate_key())
    app = create_app(
        _SETTINGS_NO_TELEMETRY,
        repository=repository,
        token_crypto=crypto,
        agent_factory=FakeAgentFactory(repository, crypto),
        token_validator=FakeTokenValidator(),
    )
    client = TestClient(app)

    response = client.get(HEALTH_PATH)

    assert response.status_code == httpx.codes.OK
    assert response.text == HEALTHY_BODY


def _rawg_base() -> str:
    return new_url_on_host(telemetry._REDACT_QUERY_PARAM_HOSTS[0])


def _exported_url_attributes(url):
    exporter = InMemorySpanExporter()
    provider = TracerProvider()
    provider.add_span_processor(telemetry.RawgKeyRedactingSpanProcessor())
    provider.add_span_processor(SimpleSpanProcessor(exporter))
    attributes = {key: url for key in telemetry._URL_SPAN_ATTRIBUTE_KEYS}
    provider.get_tracer(__name__).start_span(lowercase_token(), attributes=attributes).end()
    (recorded,) = exporter.get_finished_spans()
    recorded_attributes = recorded.attributes
    assert recorded_attributes is not None
    return [recorded_attributes[key] for key in telemetry._URL_SPAN_ATTRIBUTE_KEYS]


def test_redacting_processor_strips_the_key_param_for_the_rawg_host():
    base = _rawg_base()
    kept_param, kept_value = lowercase_token(), lowercase_token()
    url = str(httpx.URL(base, params={rawg_client.KEY_PARAM: new_opaque_token(), kept_param: kept_value}))

    exported = _exported_url_attributes(url)

    sanitized = str(httpx.URL(base, params={kept_param: kept_value}))
    assert exported == [sanitized for _ in telemetry._URL_SPAN_ATTRIBUTE_KEYS]


def test_redacting_processor_leaves_another_hosts_key_param_untouched():
    other_host_url = str(
        httpx.URL(
            f"{new_endpoint_url()}/{lowercase_token()}",
            params={rawg_client.KEY_PARAM: new_opaque_token()},
        )
    )

    exported = _exported_url_attributes(other_host_url)

    assert exported == [other_host_url for _ in telemetry._URL_SPAN_ATTRIBUTE_KEYS]


def test_redacting_processor_leaves_a_rawg_url_without_a_key_untouched():
    url = str(httpx.URL(_rawg_base(), params={lowercase_token(): lowercase_token()}))

    exported = _exported_url_attributes(url)

    assert exported == [url for _ in telemetry._URL_SPAN_ATTRIBUTE_KEYS]


def test_register_otlp_providers_adds_the_redacting_processor_to_the_tracer_provider(monkeypatch):
    _patch_otlp_collaborators(monkeypatch)

    telemetry._register_otlp_providers(_ALLOY_ENDPOINT)

    [_only_redactor] = [
        processor
        for processor in _FakeTracerProvider.last_processors
        if isinstance(processor, telemetry.RawgKeyRedactingSpanProcessor)
    ]
