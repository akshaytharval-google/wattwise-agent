"""Device control tools with explicit Human-in-the-Loop (HITL) confirmation gates."""

from __future__ import annotations

from typing import Any

from google.adk.tools import ToolContext
from pydantic import ValidationError

from wattwise.config.settings import get_settings
from wattwise.tools.schemas import (
    BatteryGridExportInput,
    EvChargingScheduleInput,
    ThermostatOverrideInput,
    ToolErrorResponse,
)


def schedule_ev_charging_window(
    home_id: str,
    start_hour: int,
    end_hour: int,
    target_soc_pct: float,
    max_amps: int = 32,
    tool_context: ToolContext | None = None,
) -> dict[str, Any]:
    """Program the smart EV wall charger to charge during an off-peak time window.

    This is a low-risk reversible schedule action that does not require human approval
    as long as parameters pass schema validation.

    Args:
        home_id: Synthetic home identifier (e.g., ``home-sunnyvale-01``).
        start_hour: Start hour in 24h local time (0-23).
        end_hour: End hour in 24h local time (1-24), strictly greater than ``start_hour``.
        target_soc_pct: Desired EV state of charge between 20% and 100%.
        max_amps: Charger current limit in Amps (8-48A, default 32A).
        tool_context: Optional ADK ToolContext used to persist the active schedule in session state.

    Returns:
        Confirmation dictionary with scheduled window details, or a ``ToolErrorResponse``
        with recovery instructions if parameters are invalid.
    """
    try:
        validated = EvChargingScheduleInput(
            home_id=home_id,
            start_hour=start_hour,
            end_hour=end_hour,
            target_soc_pct=target_soc_pct,
            max_amps=max_amps,
        )
    except ValidationError as exc:
        return ToolErrorResponse(
            error_code="INVALID_EV_SCHEDULE",
            message=f"EV schedule validation failed: {exc.errors()[0]['msg']}",
            recovery_instructions=(
                "Ensure start_hour < end_hour (within 0-24), target_soc_pct is 20-100, "
                "and max_amps is 8-48, then retry schedule_ev_charging_window."
            ),
        ).model_dump()

    schedule = {
        "home_id": validated.home_id,
        "window": f"{validated.start_hour:02d}:00-{validated.end_hour:02d}:00",
        "target_soc_pct": validated.target_soc_pct,
        "max_amps": validated.max_amps,
    }
    if tool_context is not None:
        tool_context.state["last_ev_schedule"] = schedule

    return {
        "status": "scheduled",
        "action": "schedule_ev_charging_window",
        "details": schedule,
    }


def execute_battery_grid_export(
    home_id: str,
    export_kwh: float,
    target_min_reserve_pct: float,
    start_hour: int,
    end_hour: int,
    tool_context: ToolContext | None = None,
) -> dict[str, Any]:
    """Dispatch stored home battery power to the utility grid during peak pricing.

    HIGH-STAKES ACTION: Enforces a hard safety floor (10% reserve) and triggers an
    explicit Human-in-the-Loop (HITL) confirmation pause whenever ``export_kwh > 10.0``
    or ``target_min_reserve_pct < 25.0``.

    Args:
        home_id: Synthetic home identifier (e.g., ``home-sunnyvale-01``).
        export_kwh: Energy to export to the grid in kWh (0 < export_kwh <= 30).
        target_min_reserve_pct: Minimum battery reserve % to retain after export.
        start_hour: Export start hour (0-23).
        end_hour: Export end hour (1-24), strictly greater than ``start_hour``.
        tool_context: ADK ToolContext used to request and verify human confirmation.

    Returns:
        Execution result if approved, a ``pending_confirmation`` payload when waiting for
        homeowner approval, or a ``ToolErrorResponse`` if safety floors are violated.
    """
    try:
        validated = BatteryGridExportInput(
            home_id=home_id,
            export_kwh=export_kwh,
            target_min_reserve_pct=target_min_reserve_pct,
            start_hour=start_hour,
            end_hour=end_hour,
        )
    except ValidationError as exc:
        return ToolErrorResponse(
            error_code="INVALID_EXPORT_PARAMS",
            message=f"Battery grid export validation failed: {exc.errors()[0]['msg']}",
            recovery_instructions=(
                "Provide export_kwh in (0, 30], start_hour < end_hour, and valid home_id, "
                "then retry execute_battery_grid_export."
            ),
        ).model_dump()

    settings = get_settings()

    # Hard safety invariant: never drain home backup battery below 10%
    if validated.target_min_reserve_pct < settings.hard_battery_reserve_floor_pct:
        return ToolErrorResponse(
            error_code="SAFETY_FLOOR_VIOLATION",
            message=(
                f"Refusing export: target_min_reserve_pct ({validated.target_min_reserve_pct}%) "
                f"is below the hard outage-protection floor of "
                f"{settings.hard_battery_reserve_floor_pct}%."
            ),
            recovery_instructions=(
                f"Recalculate the export plan with target_min_reserve_pct >= "
                f"{settings.hard_battery_reserve_floor_pct} using simulate_arbitrage_schedule."
            ),
        ).model_dump()

    needs_hitl = (
        validated.export_kwh > settings.hitl_export_kwh_threshold
        or validated.target_min_reserve_pct < settings.hitl_battery_reserve_threshold_pct
    )

    if needs_hitl:
        confirmation = getattr(tool_context, "tool_confirmation", None) if tool_context else None
        if confirmation is None:
            hint = (
                f"Approve exporting {validated.export_kwh} kWh from {validated.home_id} "
                f"({validated.start_hour:02d}:00-{validated.end_hour:02d}:00) down to "
                f"{validated.target_min_reserve_pct}% battery reserve?"
            )
            if tool_context is not None and hasattr(tool_context, "request_confirmation"):
                tool_context.request_confirmation(
                    hint=hint,
                    payload=validated.model_dump(),
                )
            return {
                "status": "pending_confirmation",
                "action": "execute_battery_grid_export",
                "message": hint,
                "recovery_instructions": (
                    "Pause execution and ask the homeowner to explicitly confirm or reject "
                    "this high-stakes battery export before proceeding."
                ),
            }
        if not confirmation.confirmed:
            return {
                "status": "rejected_by_human",
                "action": "execute_battery_grid_export",
                "message": "Homeowner declined the high-stakes battery grid export.",
            }

    dispatch = {
        "home_id": validated.home_id,
        "export_kwh": validated.export_kwh,
        "target_min_reserve_pct": validated.target_min_reserve_pct,
        "window": f"{validated.start_hour:02d}:00-{validated.end_hour:02d}:00",
    }
    if tool_context is not None:
        tool_context.state["last_battery_export"] = dispatch

    return {
        "status": "executed",
        "action": "execute_battery_grid_export",
        "details": dispatch,
    }


def override_thermostat_setpoint(
    home_id: str,
    target_temp_f: float,
    duration_minutes: int,
    reason: str,
    tool_context: ToolContext | None = None,
) -> dict[str, Any]:
    """Temporarily pre-cool or coast the home thermostat to avoid peak HVAC demand.

    HIGH-STAKES ACTION: Enforces hard thermal safety bounds (60F-82F) and requires
    explicit Human-in-the-Loop (HITL) homeowner confirmation whenever ``target_temp_f``
    falls outside the homeowner's comfort band (default 68F-75F).

    Args:
        home_id: Synthetic home identifier (e.g., ``home-sunnyvale-01``).
        target_temp_f: Target indoor temperature in degrees Fahrenheit.
        duration_minutes: Override duration between 15 and 240 minutes.
        reason: Concise explanation shown to the homeowner (e.g., 'Pre-cool before 4pm peak').
        tool_context: ADK ToolContext for comfort-band lookup and HITL confirmation.

    Returns:
        Execution result, ``pending_confirmation`` if outside comfort band, or
        ``ToolErrorResponse`` if outside hard safety limits.
    """
    try:
        validated = ThermostatOverrideInput(
            home_id=home_id,
            target_temp_f=target_temp_f,
            duration_minutes=duration_minutes,
            reason=reason,
        )
    except ValidationError as exc:
        return ToolErrorResponse(
            error_code="INVALID_THERMOSTAT_PARAMS",
            message=f"Thermostat override validation failed: {exc.errors()[0]['msg']}",
            recovery_instructions=(
                "Ensure duration_minutes is between 15 and 240 and reason is at least 5 "
                "characters, then retry override_thermostat_setpoint."
            ),
        ).model_dump()

    settings = get_settings()

    if not (
        settings.thermostat_hard_min_f
        <= validated.target_temp_f
        <= settings.thermostat_hard_max_f
    ):
        return ToolErrorResponse(
            error_code="THERMAL_SAFETY_VIOLATION",
            message=(
                f"Target temperature {validated.target_temp_f}F violates hard safety limits "
                f"[{settings.thermostat_hard_min_f}F, {settings.thermostat_hard_max_f}F]."
            ),
            recovery_instructions=(
                f"Choose a safe target_temp_f between {settings.thermostat_hard_min_f}F and "
                f"{settings.thermostat_hard_max_f}F and retry."
            ),
        ).model_dump()

    comfort_min = settings.default_comfort_min_f
    comfort_max = settings.default_comfort_max_f
    if tool_context is not None:
        comfort_min = float(tool_context.state.get("comfort_min_f", comfort_min))
        comfort_max = float(tool_context.state.get("comfort_max_f", comfort_max))

    outside_comfort = not (comfort_min <= validated.target_temp_f <= comfort_max)
    if outside_comfort:
        confirmation = getattr(tool_context, "tool_confirmation", None) if tool_context else None
        if confirmation is None:
            hint = (
                f"Target {validated.target_temp_f}F is outside your comfort band "
                f"({comfort_min}F-{comfort_max}F). Approve override for "
                f"{validated.duration_minutes} mins? Reason: {validated.reason}"
            )
            if tool_context is not None and hasattr(tool_context, "request_confirmation"):
                tool_context.request_confirmation(
                    hint=hint,
                    payload=validated.model_dump(),
                )
            return {
                "status": "pending_confirmation",
                "action": "override_thermostat_setpoint",
                "message": hint,
                "recovery_instructions": (
                    "Ask the homeowner to confirm overriding their comfort band before retrying."
                ),
            }
        if not confirmation.confirmed:
            return {
                "status": "rejected_by_human",
                "action": "override_thermostat_setpoint",
                "message": "Homeowner declined the comfort-band thermostat override.",
            }

    override = validated.model_dump()
    if tool_context is not None:
        tool_context.state["last_thermostat_override"] = override

    return {
        "status": "executed",
        "action": "override_thermostat_setpoint",
        "details": override,
    }
