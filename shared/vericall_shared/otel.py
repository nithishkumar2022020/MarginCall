"""Cloud Trace OpenTelemetry setup and W3C traceparent propagation helpers."""

from __future__ import annotations

import logging
import os
import uuid
from collections.abc import Mapping

from opentelemetry import trace
from opentelemetry.baggage.propagation import W3CBaggagePropagator
from opentelemetry.context import Context
from opentelemetry.propagate import set_global_textmap
from opentelemetry.propagators.composite import CompositePropagator
from opentelemetry.sdk.resources import Resource
from opentelemetry.sdk.trace import TracerProvider
from opentelemetry.sdk.trace.export import BatchSpanProcessor
from opentelemetry.trace.propagation.tracecontext import TraceContextTextMapPropagator

logger = logging.getLogger(__name__)

_TRUTHY_ENV_VALUES = frozenset({"1", "true", "yes", "on"})
_TRACECONTEXT_PROPAGATOR = TraceContextTextMapPropagator()
_INITIALIZED_SERVICES: set[str] = set()


def _cloud_trace_enabled() -> bool:
    return os.getenv("ENABLE_CLOUD_TRACE", "").strip().lower() in _TRUTHY_ENV_VALUES


def setup_otel(
    service_name: str,
    project_id: str = "gemini-sprints26hyd-1328",
) -> None:
    """Initialize OpenTelemetry tracing and W3C propagators.

    Exports spans to Google Cloud Trace ONLY when ``ENABLE_CLOUD_TRACE=true``,
    remaining completely offline-safe and non-blocking in local/unit tests.
    """
    set_global_textmap(
        CompositePropagator(
            [
                TraceContextTextMapPropagator(),
                W3CBaggagePropagator(),
            ]
        )
    )

    cache_key = f"{service_name}:{project_id}:{_cloud_trace_enabled()}"
    if cache_key in _INITIALIZED_SERVICES:
        return

    current_provider = trace.get_tracer_provider()
    if isinstance(current_provider, TracerProvider):
        provider = current_provider
    else:
        resource = Resource.create(
            {
                "service.name": service_name,
                "gcp.project_id": project_id,
            }
        )
        provider = TracerProvider(resource=resource)
        trace.set_tracer_provider(provider)

    if _cloud_trace_enabled():
        try:
            from opentelemetry.exporter.cloud_trace import CloudTraceSpanExporter

            exporter = CloudTraceSpanExporter(project_id=project_id)
            provider.add_span_processor(BatchSpanProcessor(exporter))
        except Exception as exc:  # pragma: no cover - defensive fallback if ADC missing
            logger.warning(
                "Cloud Trace exporter initialization skipped for %s (%s): %s",
                service_name,
                project_id,
                exc,
            )

    _INITIALIZED_SERVICES.add(cache_key)


def get_tracer(name: str = "vericall") -> trace.Tracer:
    """Return an OpenTelemetry Tracer instance."""
    return trace.get_tracer(name)


def inject_trace_headers(headers: dict[str, str] | None = None) -> dict[str, str]:
    """Inject W3C ``traceparent`` (and ``tracestate`` if active) into HTTP headers."""
    carrier: dict[str, str] = dict(headers) if headers is not None else {}
    _TRACECONTEXT_PROPAGATOR.inject(carrier)

    # Ensure a valid W3C traceparent header is always present for cross-service
    # A2A calls even when invoked outside an active span in standalone callers.
    has_traceparent = any(k.lower() == "traceparent" for k in carrier)
    if not has_traceparent:
        trace_id_hex = uuid.uuid4().hex
        span_id_hex = uuid.uuid4().hex[:16]
        carrier["traceparent"] = f"00-{trace_id_hex}-{span_id_hex}-01"

    return carrier


def extract_trace_context(headers: Mapping[str, str]) -> Context:
    """Extract W3C ``traceparent`` / ``tracestate`` from incoming HTTP headers."""
    normalized = {str(k).lower(): str(v) for k, v in headers.items()}
    return _TRACECONTEXT_PROPAGATOR.extract(carrier=normalized)


def get_current_trace_id() -> str:
    """Return the active 32-character lowercase hex trace ID, or ``""`` if none."""
    span_ctx = trace.get_current_span().get_span_context()
    if span_ctx is not None and span_ctx.is_valid and span_ctx.trace_id != 0:
        return f"{span_ctx.trace_id:032x}"
    return ""


def build_cloud_trace_url(project_id: str, trace_id: str) -> str:
    """Construct a deep link to Google Cloud Trace Explorer for ``trace_id``."""
    clean_trace_id = trace_id.strip()
    clean_project_id = project_id.strip()
    if not clean_trace_id or not clean_project_id:
        return ""
    return (
        f"https://console.cloud.google.com/traces/list"
        f"?project={clean_project_id}&tid={clean_trace_id}"
    )
