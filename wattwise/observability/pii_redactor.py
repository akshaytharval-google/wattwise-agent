"""Active PII redaction pipeline for logs, telemetry payloads, and persistent memory."""

from __future__ import annotations

import re
from typing import Any

from wattwise.config.settings import get_settings

# Ordered patterns for common homeowner & credential PII
_PII_PATTERNS: list[tuple[str, re.Pattern[str]]] = [
    (
        "[REDACTED_API_KEY]",
        re.compile(r"\bAIza[0-9A-Za-z\-_]{30,45}\b"),
    ),
    (
        "[REDACTED_EMAIL]",
        re.compile(r"\b[A-Za-z0-9._%+-]+@[A-Za-z0-9.-]+\.[A-Za-z]{2,}\b"),
    ),
    (
        "[REDACTED_SSN]",
        re.compile(r"\b\d{3}-\d{2}-\d{4}\b"),
    ),
    (
        "[REDACTED_UTILITY_ACCOUNT]",
        re.compile(r"\b(?:ACCT|UTIL|MTR)[-\s]?[A-Z0-9]{6,14}\b", re.IGNORECASE),
    ),
    (
        "[REDACTED_PHONE]",
        re.compile(r"(?<!\d)(?:\+?1[-.\s]?)?\(?\d{3}\)?[-.\s]\d{3}[-.\s]\d{4}(?!\d)"),
    ),
    (
        "[REDACTED_ADDRESS]",
        re.compile(
            r"\b\d{1,5}\s+[A-Za-z0-9.\s]{2,30}\s"
            r"(?:Street|St|Avenue|Ave|Road|Rd|Boulevard|Blvd|Drive|Dr|Lane|Ln|Way|Court|Ct)\b\.?",
            re.IGNORECASE,
        ),
    ),
]


def redact_text_local(text: str) -> str:
    """Scrub sensitive homeowner PII and credentials using deterministic regex patterns."""
    redacted = text
    for placeholder, pattern in _PII_PATTERNS:
        redacted = pattern.sub(placeholder, redacted)
    return redacted


def redact_text_cloud_dlp(text: str, project_id: str) -> str:
    """De-identify PII using Google Cloud Sensitive Data Protection (Cloud DLP API)."""
    from google.cloud import dlp_v2

    dlp_client = dlp_v2.DlpServiceClient()
    parent = f"projects/{project_id}"
    inspect_config = {
        "info_types": [
            {"name": "EMAIL_ADDRESS"},
            {"name": "PHONE_NUMBER"},
            {"name": "STREET_ADDRESS"},
            {"name": "US_SOCIAL_SECURITY_NUMBER"},
            {"name": "PERSON_NAME"},
        ]
    }
    deidentify_config = {
        "info_type_transformations": {
            "transformations": [
                {"primitive_transformation": {"replace_with_info_type_config": {}}}
            ]
        }
    }
    response = dlp_client.deidentify_content(
        request={
            "parent": parent,
            "inspect_config": inspect_config,
            "deidentify_config": deidentify_config,
            "item": {"value": text},
        }
    )
    return response.item.value


def redact_text(text: str) -> str:
    """Redact PII from text using Cloud DLP when configured, always applying local scrubbing."""
    settings = get_settings()
    scrubbed = redact_text_local(text)
    if settings.use_cloud_dlp and settings.gcp_project_id:
        try:
            scrubbed = redact_text_cloud_dlp(scrubbed, settings.gcp_project_id)
        except Exception:
            # Never fail closed on telemetry/logging if Cloud DLP is unreachable;
            # local deterministic redaction has already been applied.
            pass
    return scrubbed


def redact_payload(value: Any) -> Any:
    """Recursively scrub PII from strings, dicts, lists, and tuples."""
    if isinstance(value, str):
        return redact_text(value)
    if isinstance(value, dict):
        return {str(k): redact_payload(v) for k, v in value.items()}
    if isinstance(value, list):
        return [redact_payload(item) for item in value]
    if isinstance(value, tuple):
        return tuple(redact_payload(item) for item in value)
    return value
