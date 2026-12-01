"""Structured JSON logging with built-in PII redaction and Intent-vs-Outcome capture."""

from __future__ import annotations

import json
import logging
from datetime import UTC, datetime
from typing import Any

from opentelemetry import trace

from wattwise.config.settings import get_settings
from wattwise.observability.pii_redactor import redact_payload, redact_text


class StructuredJsonFormatter(logging.Formatter):
    """Formats log records as single-line JSON with trace correlation and PII scrubbing."""

    def format(self, record: logging.LogRecord) -> str:
        span = trace.get_current_span()
        span_ctx = span.get_span_context() if span else None
        trace_id = (
            format(span_ctx.trace_id, "032x")
            if span_ctx and span_ctx.is_valid
            else None
        )
        span_id = (
            format(span_ctx.span_id, "016x")
            if span_ctx and span_ctx.is_valid
            else None
        )

        payload: dict[str, Any] = {
            "timestamp": datetime.now(UTC).isoformat(),
            "severity": record.levelname,
            "logger": record.name,
            "message": redact_text(record.getMessage()),
            "trace_id": trace_id,
            "span_id": span_id,
        }

        extra_fields = getattr(record, "structured_fields", None)
        if isinstance(extra_fields, dict):
            payload.update(redact_payload(extra_fields))

        if record.exc_info:
            payload["exception"] = redact_text(self.formatException(record.exc_info))

        return json.dumps(payload, default=str)


def get_logger(name: str = "wattwise") -> logging.Logger:
    """Return a logger configured with structured JSON formatting."""
    logger = logging.getLogger(name)
    if not logger.handlers:
        handler = logging.StreamHandler()
        handler.setFormatter(StructuredJsonFormatter())
        logger.addHandler(handler)
        logger.propagate = False
    logger.setLevel(getattr(logging, get_settings().log_level.upper(), logging.INFO))
    return logger


def log_event(logger: logging.Logger, event_type: str, **fields: Any) -> None:
    """Emit a structured JSON event with automatic PII redaction."""
    logger.info(
        event_type,
        extra={"structured_fields": {"event_type": event_type, **fields}},
    )


def log_tool_intent(
    logger: logging.Logger,
    *,
    agent_name: str,
    tool_name: str,
    intended_args: dict[str, Any],
    session_id: str | None = None,
    rationale: str | None = None,
) -> None:
    """Record the agent's intended action BEFORE tool execution."""
    log_event(
        logger,
        "tool_intent",
        phase="intent",
        agent_name=agent_name,
        tool_name=tool_name,
        session_id=session_id,
        intended_args=intended_args,
        rationale=rationale or f"Agent {agent_name} intends to invoke {tool_name}",
    )


def log_tool_outcome(
    logger: logging.Logger,
    *,
    agent_name: str,
    tool_name: str,
    status: str,
    outcome: Any,
    latency_ms: float,
    session_id: str | None = None,
) -> None:
    """Record the actual tool execution outcome AFTER tool execution."""
    log_event(
        logger,
        "tool_outcome",
        phase="outcome",
        agent_name=agent_name,
        tool_name=tool_name,
        session_id=session_id,
        status=status,
        outcome=outcome,
        latency_ms=round(latency_ms, 2),
    )
