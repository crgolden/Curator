from __future__ import annotations

import contextlib
import logging
import os
import threading
from datetime import UTC, datetime
from logging.handlers import QueueHandler, QueueListener
from queue import SimpleQueue
from typing import Any, Final, cast

import httpx
from elasticsearch import Elasticsearch
from fastapi import FastAPI
from opentelemetry import metrics, trace
from opentelemetry.context import Context
from opentelemetry.exporter.otlp.proto.grpc.metric_exporter import OTLPMetricExporter
from opentelemetry.exporter.otlp.proto.grpc.trace_exporter import OTLPSpanExporter
from opentelemetry.instrumentation.fastapi import FastAPIInstrumentor
from opentelemetry.instrumentation.httpx import HTTPXClientInstrumentor
from opentelemetry.instrumentation.psycopg import PsycopgInstrumentor
from opentelemetry.metrics import CallbackOptions, Observation
from opentelemetry.sdk.metrics import MeterProvider
from opentelemetry.sdk.metrics.export import PeriodicExportingMetricReader
from opentelemetry.sdk.resources import SERVICE_NAME, Resource
from opentelemetry.sdk.trace import Span, SpanProcessor, TracerProvider
from opentelemetry.sdk.trace.export import BatchSpanProcessor

from curator import telemetry_io
from curator.caller_trace import name_address
from curator.enrichment import rawg_client
from curator.settings import Settings

SERVICE_NAME_VALUE: Final = "crgolden-curator"
_HEALTH_EXCLUDED_URLS: Final = "health"

_METRIC_EXPORT_INTERVAL_MILLIS: Final = 15_000
_EXPORT_TIMEOUT_SECONDS: Final = 30

_OTLP_EXPORTER_LOGGER: Final = "opentelemetry.exporter.otlp.proto.grpc.exporter"

_SEMCONV_STABILITY_OPT_IN_ENV: Final = "OTEL_SEMCONV_STABILITY_OPT_IN"
_SEMCONV_STABILITY_OPT_IN: Final = "http,database"

_REDACT_QUERY_PARAM_HOSTS: Final = (httpx.URL(rawg_client.RAWG_BASE_URL).host,)
_URL_SPAN_ATTRIBUTE_KEYS: Final = ("http.url", "url.full")


def _without_rawg_key(url: str) -> str | None:
    parsed = httpx.URL(url)
    if parsed.host not in _REDACT_QUERY_PARAM_HOSTS or rawg_client.KEY_PARAM not in parsed.params:
        return None
    return str(
        parsed.copy_with(params={key: value for key, value in parsed.params.items() if key != rawg_client.KEY_PARAM})
    )


class RawgKeyRedactingSpanProcessor(SpanProcessor):
    def on_start(self, span: Span, parent_context: Context | None = None) -> None:
        attributes = span.attributes or {}
        for attribute_key in _URL_SPAN_ATTRIBUTE_KEYS:
            value = attributes.get(attribute_key)
            sanitized = _without_rawg_key(value) if isinstance(value, str) else None
            if sanitized is not None:
                span.set_attribute(attribute_key, sanitized)


_ES_DATA_STREAM: Final = "logs-app-curator"
_ES_CREATE_OP_TYPE: Final = "create"

ELASTIC_TRANSPORT_LOGGER: Final = "elastic_transport"
ELASTICSEARCH_LOGGER: Final = "elasticsearch"

TIMESTAMP_FIELD: Final = "@timestamp"
MESSAGE_FIELD: Final = "message"
LOG_LEVEL_FIELD: Final = "log.level"
SERVICE_NAME_FIELD: Final = "service.name"
LOGGER_NAME_FIELD: Final = "logger.name"
STACK_TRACE_FIELD: Final = "error.stack_trace"

ELASTICSEARCH_CREDENTIALS_MISSING: Final = "An Elasticsearch node needs both a username and a password."

_ES_FAILURE_REPORT_EVERY: Final = 100
FIRST_FAILURE: Final = 1
SHIPPING_FAILED_MESSAGE: Final = (
    "curator.telemetry: Elasticsearch log shipping has failed {count} time(s); most recent {kind}: {error}"
)

QUEUE_ATTRIBUTE: Final = "queue"
QUEUE_ACTIVE_GAUGE: Final = "curator.servicebus.queue.active"
QUEUE_ACTIVE_DESCRIPTION: Final = "Active message count per Service Bus queue, refreshed by QueueDepthMonitor."
QUEUE_DEAD_LETTER_GAUGE: Final = "curator.servicebus.queue.deadletter"
QUEUE_DEAD_LETTER_DESCRIPTION: Final = (
    "Dead-lettered message count per Service Bus queue, refreshed by QueueDepthMonitor."
)

_LEVEL_NAMES: Final = {
    "DEBUG": "Debug",
    "INFO": "Information",
    "WARNING": "Warning",
    "ERROR": "Error",
    "CRITICAL": "Fatal",
}

_otel_lock = threading.Lock()
_otel_configured = False

_es_logging_lock = threading.Lock()
_es_logging_configured = False


def configure_telemetry(app: FastAPI, settings: Settings) -> None:
    _configure_tracing_and_metrics(app, settings)
    _configure_elasticsearch_logging(settings)


def _configure_tracing_and_metrics(app: FastAPI, settings: Settings) -> None:
    if not settings.alloy_endpoint:
        return

    _opt_in_to_stable_semconv()
    _register_otlp_providers(settings.alloy_endpoint)
    _instrument_app(app)


def _opt_in_to_stable_semconv() -> None:
    os.environ.setdefault(_SEMCONV_STABILITY_OPT_IN_ENV, _SEMCONV_STABILITY_OPT_IN)


def _register_otlp_providers(alloy_endpoint: str) -> None:
    global _otel_configured
    with _otel_lock:
        if _otel_configured:
            return

        resource = Resource.create({SERVICE_NAME: SERVICE_NAME_VALUE})

        tracer_provider = TracerProvider(resource=resource)
        tracer_provider.add_span_processor(RawgKeyRedactingSpanProcessor())
        tracer_provider.add_span_processor(
            BatchSpanProcessor(OTLPSpanExporter(endpoint=alloy_endpoint, timeout=_EXPORT_TIMEOUT_SECONDS))
        )
        trace.set_tracer_provider(tracer_provider)

        meter_provider = MeterProvider(
            resource=resource,
            metric_readers=[
                PeriodicExportingMetricReader(
                    OTLPMetricExporter(endpoint=alloy_endpoint, timeout=_EXPORT_TIMEOUT_SECONDS),
                    export_interval_millis=_METRIC_EXPORT_INTERVAL_MILLIS,
                )
            ],
        )
        metrics.set_meter_provider(meter_provider)

        psycopg_instrumentor = PsycopgInstrumentor()
        if not psycopg_instrumentor.is_instrumented_by_opentelemetry:
            psycopg_instrumentor.instrument()

        httpx_instrumentor = HTTPXClientInstrumentor()
        if not httpx_instrumentor.is_instrumented_by_opentelemetry:
            httpx_instrumentor.instrument()

        _otel_configured = True


def shutdown_telemetry() -> None:
    if not _otel_configured:
        return
    with contextlib.suppress(Exception):
        cast(TracerProvider, trace.get_tracer_provider()).shutdown()
    with contextlib.suppress(Exception):
        cast(MeterProvider, metrics.get_meter_provider()).shutdown()


def _instrument_app(app: FastAPI) -> None:
    FastAPIInstrumentor.instrument_app(app, excluded_urls=_HEALTH_EXCLUDED_URLS, server_request_hook=name_address)


def _configure_elasticsearch_logging(settings: Settings) -> None:
    if not settings.elasticsearch_node:
        return
    if not (settings.elasticsearch_username and settings.elasticsearch_password):
        raise ValueError(ELASTICSEARCH_CREDENTIALS_MISSING)

    global _es_logging_configured
    with _es_logging_lock:
        if _es_logging_configured:
            return

        client = Elasticsearch(
            settings.elasticsearch_node,
            basic_auth=(settings.elasticsearch_username, settings.elasticsearch_password),
        )
        handler = _ElasticsearchLogHandler(client)

        logging.getLogger(ELASTIC_TRANSPORT_LOGGER).propagate = False
        logging.getLogger(ELASTICSEARCH_LOGGER).propagate = False

        named_level = logging.getLevelName(settings.log_level)
        level = named_level if isinstance(named_level, int) else logging.WARNING

        log_queue: SimpleQueue[logging.LogRecord] = SimpleQueue()
        queue_handler = QueueHandler(log_queue)
        queue_handler.setLevel(level)
        queue_handler.addFilter(_ExcludeLogger(_OTLP_EXPORTER_LOGGER))
        listener = QueueListener(log_queue, handler, respect_handler_level=True)
        listener.start()

        root_logger = logging.getLogger()
        root_logger.addHandler(queue_handler)
        root_logger.setLevel(min(level, logging.INFO))

        _es_logging_configured = True


class _ExcludeLogger(logging.Filter):
    def __init__(self, logger_name: str) -> None:
        super().__init__()
        self._logger_name = logger_name

    def filter(self, record: logging.LogRecord) -> bool:
        return not record.name.startswith(self._logger_name)


def format_log_record(record: logging.LogRecord) -> dict[str, Any]:
    doc: dict[str, Any] = {
        TIMESTAMP_FIELD: datetime.fromtimestamp(record.created, tz=UTC).isoformat(),
        MESSAGE_FIELD: record.getMessage(),
        LOG_LEVEL_FIELD: _LEVEL_NAMES.get(record.levelname, record.levelname),
        SERVICE_NAME_FIELD: SERVICE_NAME_VALUE,
        LOGGER_NAME_FIELD: record.name,
    }
    if record.exc_info:
        doc[STACK_TRACE_FIELD] = logging.Formatter().formatException(record.exc_info)
    return doc


class _ElasticsearchLogHandler(logging.Handler):
    def __init__(self, client: Elasticsearch) -> None:
        super().__init__()
        self._client = client
        self.failure_count = 0

    def emit(self, record: logging.LogRecord) -> None:
        try:
            self._client.index(
                index=_ES_DATA_STREAM,
                document=format_log_record(record),
                op_type=_ES_CREATE_OP_TYPE,
                require_data_stream=True,
            )
        except Exception as exc:
            self.failure_count += 1
            if self.failure_count == FIRST_FAILURE or self.failure_count % _ES_FAILURE_REPORT_EVERY == 0:
                telemetry_io.write_error(
                    SHIPPING_FAILED_MESSAGE.format(count=self.failure_count, kind=type(exc).__name__, error=exc)
                )


_QUEUE_DEPTH_METER = metrics.get_meter(__name__)
_QUEUE_ACTIVE_COUNTS: dict[str, int] = {}
_QUEUE_DEAD_LETTER_COUNTS: dict[str, int] = {}


def _observe_queue_active(_options: CallbackOptions) -> list[Observation]:
    return [Observation(count, {QUEUE_ATTRIBUTE: queue}) for queue, count in _QUEUE_ACTIVE_COUNTS.items()]


def _observe_queue_dead_letter(_options: CallbackOptions) -> list[Observation]:
    return [Observation(count, {QUEUE_ATTRIBUTE: queue}) for queue, count in _QUEUE_DEAD_LETTER_COUNTS.items()]


_QUEUE_DEPTH_METER.create_observable_gauge(
    QUEUE_ACTIVE_GAUGE,
    callbacks=[_observe_queue_active],
    description=QUEUE_ACTIVE_DESCRIPTION,
)
_QUEUE_DEPTH_METER.create_observable_gauge(
    QUEUE_DEAD_LETTER_GAUGE,
    callbacks=[_observe_queue_dead_letter],
    description=QUEUE_DEAD_LETTER_DESCRIPTION,
)


def record_queue_depth(queue: str, active_message_count: int, dead_letter_message_count: int) -> None:
    _QUEUE_ACTIVE_COUNTS[queue] = active_message_count
    _QUEUE_DEAD_LETTER_COUNTS[queue] = dead_letter_message_count
