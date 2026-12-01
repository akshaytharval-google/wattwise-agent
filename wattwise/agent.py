"""Multi-agent ADK architecture and App/Runner wiring for WattWise."""

from __future__ import annotations

import os
from pathlib import Path
from typing import Any

from google.adk.agents import LlmAgent
from google.adk.agents.callback_context import CallbackContext
from google.adk.agents.context_cache_config import ContextCacheConfig
from google.adk.apps import App
from google.adk.apps.app import EventsCompactionConfig
from google.adk.runners import Runner
from google.adk.sessions import DatabaseSessionService

from wattwise.config.secrets import bootstrap_runtime_secrets
from wattwise.config.settings import Settings, get_settings
from wattwise.memory.store import AsyncPreferenceMemoryStore
from wattwise.observability.tracing import configure_tracing
from wattwise.plugins.policy_plugin import WattWisePolicyPlugin
from wattwise.prompts.constitutions import (
    ARBITRAGE_PLANNER_INSTRUCTION,
    COORDINATOR_INSTRUCTION,
    DEVICE_CONTROL_AGENT_INSTRUCTION,
    TELEMETRY_AGENT_INSTRUCTION,
)
from wattwise.tools import (
    execute_battery_grid_export,
    fetch_home_energy_telemetry,
    get_solar_and_grid_alert_forecast,
    get_utility_tou_tariff_schedule,
    override_thermostat_setpoint,
    schedule_ev_charging_window,
    simulate_arbitrage_schedule,
)

# Initialize tracing and runtime secrets (no-op if key is supplied later via env)
configure_tracing("wattwise-agent")
bootstrap_runtime_secrets()

_memory_store = AsyncPreferenceMemoryStore()


async def _async_memory_consolidation_callback(
    callback_context: CallbackContext,
) -> None:
    """Schedule non-blocking background memory consolidation after each coordinator turn."""
    state = dict(callback_context.state) if hasattr(callback_context, "state") else {}
    extracted_prefs = {
        k: v
        for k, v in state.items()
        if k
        in {
            "comfort_min_f",
            "comfort_max_f",
            "last_ev_schedule",
            "last_battery_export",
            "last_thermostat_override",
        }
    }
    if not extracted_prefs:
        return

    session = getattr(callback_context, "session", None)
    user_id = getattr(session, "user_id", "default-homeowner")
    session_id = getattr(session, "id", "default-session")
    summary = f"Updated homeowner energy actions/preferences: {sorted(extracted_prefs.keys())}"

    _memory_store.schedule_background_consolidation(
        user_id=str(user_id),
        session_id=str(session_id),
        raw_summary=summary,
        preferences=extracted_prefs,
    )


def build_agents(settings: Settings | None = None) -> LlmAgent:
    """Construct the multi-agent WattWise hierarchy with strategic Flash/Pro model routing."""
    cfg = settings or get_settings()

    # 1. Fast model (Flash) for low-latency telemetry, tariffs, and forecast lookups
    telemetry_and_tariff_agent = LlmAgent(
        name="telemetry_and_tariff_agent",
        model=cfg.fast_model,
        description=(
            "Fetches live synthetic home solar/battery/EV telemetry, utility TOU tariff rates, "
            "and solar/Flex-Alert grid forecasts."
        ),
        instruction=TELEMETRY_AGENT_INSTRUCTION,
        tools=[
            fetch_home_energy_telemetry,
            get_utility_tou_tariff_schedule,
            get_solar_and_grid_alert_forecast,
        ],
    )

    # 2. High-reasoning model (Pro) for multi-constraint arbitrage planning & trade-off analysis
    arbitrage_planner_agent = LlmAgent(
        name="arbitrage_planner_agent",
        model=cfg.reasoning_model,
        description=(
            "Runs multi-constraint EV charging and peak battery export optimization, calculating "
            "USD savings, CO2 avoided, and HITL safety flags."
        ),
        instruction=ARBITRAGE_PLANNER_INSTRUCTION,
        tools=[simulate_arbitrage_schedule],
    )

    # 3. Fast model (Flash) for deterministic device execution with HITL confirmation hooks
    device_control_agent = LlmAgent(
        name="device_control_agent",
        model=cfg.fast_model,
        description=(
            "Executes EV charging schedules, peak battery grid exports, and thermostat overrides "
            "with Human-in-the-Loop confirmation gates on high-stakes actions."
        ),
        instruction=DEVICE_CONTROL_AGENT_INSTRUCTION,
        tools=[
            schedule_ev_charging_window,
            execute_battery_grid_export,
            override_thermostat_setpoint,
        ],
    )

    # Root Coordinator (Flash) orchestrating specialized sub-agents
    coordinator = LlmAgent(
        name="wattwise_coordinator",
        model=cfg.fast_model,
        description="Root WattWise coordinator for home energy and EV arbitrage optimization.",
        instruction=COORDINATOR_INSTRUCTION,
        sub_agents=[
            telemetry_and_tariff_agent,
            arbitrage_planner_agent,
            device_control_agent,
        ],
        after_agent_callback=_async_memory_consolidation_callback,
    )
    return coordinator


def build_app(settings: Settings | None = None) -> App:
    """Build the ADK App with history compaction and policy/observability plugins."""
    cfg = settings or get_settings()
    coordinator = build_agents(cfg)
    return App(
        name="wattwise",
        root_agent=coordinator,
        plugins=[WattWisePolicyPlugin()],
        context_cache_config=ContextCacheConfig(
            min_tokens=2048,
            ttl_seconds=600,
            cache_intervals=10,
        ),
        events_compaction_config=EventsCompactionConfig(
            compaction_interval=cfg.compaction_interval,
            overlap_size=cfg.compaction_overlap_size,
        ),
    )


def build_runner(settings: Settings | None = None) -> Runner:
    """Build an ADK Runner backed by persistent SQLite/SQLAlchemy DatabaseSessionService."""
    cfg = settings or get_settings()
    if cfg.session_db_url.startswith("sqlite"):
        # Ensure local data directory exists for SQLite persistence
        db_file = cfg.session_db_url.split("///")[-1]
        Path(os.path.dirname(db_file) or ".").mkdir(parents=True, exist_ok=True)

    session_service = DatabaseSessionService(db_url=cfg.session_db_url)
    return Runner(
        app=build_app(cfg),
        session_service=session_service,
    )


# Standard ADK entrypoints discovered by `adk web`, `adk run`, and `adk eval`
app = build_app()
root_agent: Any = app.root_agent
