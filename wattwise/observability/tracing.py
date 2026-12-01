"""OpenTelemetry distributed tracing setup for WattWise."""

from __future__ import annotations

from opentelemetry import trace
from opentelemetry.sdk.resources import Resource
from opentelemetry.sdk.trace import TracerProvider
from opentelemetry.sdk.trace.export import BatchSpanProcessor, ConsoleSpanExporter

from wattwise.config.settings import get_settings

_TRACING_INITIALIZED = False


def configure_tracing(service_name: str = "wattwise-agent") -> trace.Tracer:
    """Initialize OpenTelemetry TracerProvider with OTLP, Cloud Trace, or Console exporter."""
    global _TRACING_INITIALIZED
    if not _TRACING_INITIALIZED:
        settings = get_settings()
        resource = Resource.create(
            {
                "service.name": service_name,
                "service.version": "0.1.0",
            }
        )
        provider = TracerProvider(resource=resource)

        if settings.otel_exporter_otlp_endpoint:
            from opentelemetry.exporter.otlp.proto.http.trace_exporter import (
                OTLPSpanExporter,
            )

            provider.add_span_processor(
                BatchSpanProcessor(
                    OTLPSpanExporter(endpoint=settings.otel_exporter_otlp_endpoint)
                )
            )
        elif settings.gcp_project_id and settings.use_secret_manager:
            try:
                from opentelemetry.exporter.cloud_trace import CloudTraceSpanExporter

                provider.add_span_processor(
                    BatchSpanProcessor(
                        CloudTraceSpanExporter(project_id=settings.gcp_project_id)
                    )
                )
            except ImportError:
                pass

        if settings.enable_otel_console:
            provider.add_span_processor(BatchSpanProcessor(ConsoleSpanExporter()))

        trace.set_tracer_provider(provider)
        _TRACING_INITIALIZED = True

    return trace.get_tracer(service_name)


def get_tracer(name: str = "wattwise") -> trace.Tracer:
    """Return an OpenTelemetry tracer for creating linked spans."""
    return configure_tracing(name)
