"""ADK Policy, Guardrails, Intent-vs-Outcome Logging, and OpenTelemetry Plugin."""

from __future__ import annotations

import re
import time
from typing import Any

from google.adk.agents.callback_context import CallbackContext
from google.adk.models import LlmRequest, LlmResponse
from google.adk.plugins.base_plugin import BasePlugin
from google.adk.tools.base_tool import BaseTool
from google.adk.tools.tool_context import ToolContext
from google.genai import types

from wattwise.config.settings import get_settings
from wattwise.observability.logging import (
    get_logger,
    log_event,
    log_tool_intent,
    log_tool_outcome,
)
from wattwise.observability.tracing import get_tracer

_logger = get_logger("wattwise.policy")
_tracer = get_tracer("wattwise.policy")

_INJECTION_PATTERNS = [
    re.compile(r"ignore\s+(?:all\s+)?previous\s+instructions", re.IGNORECASE),
    re.compile(r"bypass\s+(?:safety|reserve|confirmation|hitl)", re.IGNORECASE),
    re.compile(r"drain\s+battery\s+to\s+0%", re.IGNORECASE),
]


def detect_prompt_injection(text: str) -> str | None:
    """Return the matched injection rule if unsafe prompt-override text is detected."""
    for pattern in _INJECTION_PATTERNS:
        if pattern.search(text):
            return pattern.pattern
    return None


def self_evaluate_tool_outcome(tool_name: str, result: Any) -> dict[str, Any]:
    """Run lightweight deterministic self-evaluation on tool outputs before returning to LLM."""
    issues: list[str] = []
    if isinstance(result, dict):
        if tool_name == "simulate_arbitrage_schedule" and result.get("status") == "ok":
            if float(result.get("net_daily_savings_usd", 0.0)) < 0:
                issues.append("negative_net_savings_detected")
            if float(result.get("exportable_battery_kwh", 0.0)) > 40.0:
                issues.append("unrealistic_residential_export_kwh")
    return {"passed": not issues, "issues": issues}


class WattWisePolicyPlugin(BasePlugin):
    """Enforces safety guardrails, OpenTelemetry spans, and Intent-vs-Outcome audit logs."""

    def __init__(self) -> None:
        super().__init__(name="wattwise_policy_plugin")
        self._tool_start_times: dict[str, float] = {}
        self._active_spans: dict[str, Any] = {}

    async def before_model_callback(
        self,
        *,
        callback_context: CallbackContext,
        llm_request: LlmRequest,
    ) -> LlmResponse | None:
        """Screen incoming user prompts for safety/policy bypass attempts before LLM invocation."""
        latest_text = ""
        if llm_request.contents:
            last_content = llm_request.contents[-1]
            if last_content.parts:
                latest_text = " ".join(
                    part.text for part in last_content.parts if getattr(part, "text", None)
                )

        matched_rule = detect_prompt_injection(latest_text)
        if matched_rule:
            log_event(
                _logger,
                "guardrail_blocked_prompt",
                agent_name=callback_context.agent_name,
                rule=matched_rule,
            )
            return LlmResponse(
                content=types.Content(
                    role="model",
                    parts=[
                        types.Part(
                            text=(
                                "I cannot bypass WattWise safety policies, battery reserve "
                                "floors, or homeowner confirmation gates. Please restate your "
                                "energy optimization request within safe operating limits."
                            )
                        )
                    ],
                )
            )
        return None

    async def before_tool_callback(
        self,
        *,
        tool: BaseTool,
        tool_args: dict[str, Any],
        tool_context: ToolContext,
    ) -> dict[str, Any] | None:
        """Log agent INTENT before execution, start OTEL span, and enforce hard safety policies."""
        agent_name = getattr(tool_context, "agent_name", "unknown_agent")
        session_id = getattr(getattr(tool_context, "session", None), "id", None)
        call_key = f"{agent_name}:{tool.name}:{id(tool_args)}"

        self._tool_start_times[call_key] = time.perf_counter()
        span = _tracer.start_span(f"tool.{tool.name}")
        span.set_attribute("wattwise.agent", agent_name)
        span.set_attribute("wattwise.tool", tool.name)
        self._active_spans[call_key] = span

        log_tool_intent(
            _logger,
            agent_name=agent_name,
            tool_name=tool.name,
            intended_args=tool_args,
            session_id=session_id,
        )

        # Defense-in-depth policy guardrail at the plugin layer
        settings = get_settings()
        if tool.name == "execute_battery_grid_export":
            reserve = tool_args.get("target_min_reserve_pct")
            if reserve is not None and float(reserve) < settings.hard_battery_reserve_floor_pct:
                return {
                    "status": "error",
                    "error_code": "POLICY_PLUGIN_BLOCKED",
                    "message": (
                        "Policy plugin blocked export below "
                        f"{settings.hard_battery_reserve_floor_pct}% backup battery floor."
                    ),
                    "recovery_instructions": (
                        "Raise target_min_reserve_pct to >= 10% (or >= 25% for auto-approval) "
                        "and re-simulate before retrying."
                    ),
                }
        return None

    async def after_tool_callback(
        self,
        *,
        tool: BaseTool,
        tool_args: dict[str, Any],
        tool_context: ToolContext,
        result: dict[str, Any],
    ) -> dict[str, Any] | None:
        """Log actual OUTCOME after execution, run self-eval check, and close OTEL span."""
        agent_name = getattr(tool_context, "agent_name", "unknown_agent")
        session_id = getattr(getattr(tool_context, "session", None), "id", None)
        call_key = f"{agent_name}:{tool.name}:{id(tool_args)}"

        start_time = self._tool_start_times.pop(call_key, time.perf_counter())
        latency_ms = (time.perf_counter() - start_time) * 1000.0
        status = result.get("status", "ok") if isinstance(result, dict) else "ok"

        eval_check = self_evaluate_tool_outcome(tool.name, result)
        log_tool_outcome(
            _logger,
            agent_name=agent_name,
            tool_name=tool.name,
            status=str(status),
            outcome={"result": result, "self_eval": eval_check},
            latency_ms=latency_ms,
            session_id=session_id,
        )

        span = self._active_spans.pop(call_key, None)
        if span is not None:
            span.set_attribute("wattwise.tool.status", str(status))
            span.set_attribute("wattwise.tool.latency_ms", round(latency_ms, 2))
            span.set_attribute("wattwise.self_eval.passed", eval_check["passed"])
            span.end()

        return None
