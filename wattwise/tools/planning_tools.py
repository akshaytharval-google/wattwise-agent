"""Deterministic energy arbitrage simulation tools for WattWise."""

from __future__ import annotations

from typing import Any

from pydantic import ValidationError

from wattwise.config.settings import get_settings
from wattwise.tools.schemas import (
    ArbitrageSimulationInput,
    ArbitrageSimulationOutput,
    ToolErrorResponse,
)

# Synthetic average peak grid carbon intensity offset (kg CO2 per exported kWh)
_PEAK_CO2_KG_PER_KWH = 0.42


def simulate_arbitrage_schedule(
    battery_soc_pct: float,
    battery_capacity_kwh: float,
    ev_soc_pct: float,
    ev_target_soc_pct: float,
    ev_capacity_kwh: float,
    off_peak_import_rate: float,
    peak_export_rate: float,
    min_reserve_pct: float = 25.0,
) -> dict[str, Any]:
    """Simulate a 24-hour EV charging and peak battery export arbitrage plan.

    Computes exact kWh required for EV charging during super-off-peak hours, safe
    exportable home-battery capacity above ``min_reserve_pct``, projected USD savings,
    estimated CO2 avoided, and whether executing the plan requires Human-in-the-Loop
    (HITL) homeowner confirmation.

    Args:
        battery_soc_pct: Current home battery state of charge (0-100%).
        battery_capacity_kwh: Total home battery capacity in kWh.
        ev_soc_pct: Current EV state of charge (0-100%).
        ev_target_soc_pct: Desired EV state of charge by morning departure (0-100%).
        ev_capacity_kwh: Total EV battery capacity in kWh.
        off_peak_import_rate: Super-off-peak electricity import price in USD/kWh.
        peak_export_rate: Effective peak export credit (base + flex bonus) in USD/kWh.
        min_reserve_pct: Minimum home battery reserve % to preserve (10-80%, default 25%).

    Returns:
        A validated ``ArbitrageSimulationOutput`` dictionary, or a ``ToolErrorResponse``
        explaining how to adjust invalid parameters.
    """
    try:
        validated = ArbitrageSimulationInput(
            battery_soc_pct=battery_soc_pct,
            battery_capacity_kwh=battery_capacity_kwh,
            ev_soc_pct=ev_soc_pct,
            ev_target_soc_pct=ev_target_soc_pct,
            ev_capacity_kwh=ev_capacity_kwh,
            min_reserve_pct=min_reserve_pct,
            off_peak_import_rate=off_peak_import_rate,
            peak_export_rate=peak_export_rate,
        )
    except ValidationError as exc:
        return ToolErrorResponse(
            error_code="INVALID_SIMULATION_PARAMS",
            message=f"Arbitrage simulation parameter error: {exc.errors()[0]['msg']}",
            recovery_instructions=(
                "Ensure percentages are in [0, 100], min_reserve_pct is in [10, 80], "
                "capacities > 0, and rates are positive, then retry simulate_arbitrage_schedule."
            ),
        ).model_dump()

    settings = get_settings()

    ev_delta_pct = max(0.0, validated.ev_target_soc_pct - validated.ev_soc_pct)
    ev_charge_needed_kwh = round((ev_delta_pct / 100.0) * validated.ev_capacity_kwh, 2)
    ev_charge_cost_usd = round(ev_charge_needed_kwh * validated.off_peak_import_rate, 2)

    exportable_pct = max(0.0, validated.battery_soc_pct - validated.min_reserve_pct)
    exportable_battery_kwh = round((exportable_pct / 100.0) * validated.battery_capacity_kwh, 2)
    projected_export_revenue_usd = round(exportable_battery_kwh * validated.peak_export_rate, 2)

    # Compare against naive peak EV charging at 3x off-peak rate as baseline
    naive_ev_cost = ev_charge_needed_kwh * max(
        validated.peak_export_rate, validated.off_peak_import_rate * 2.5
    )
    ev_shift_savings = max(0.0, naive_ev_cost - ev_charge_cost_usd)
    net_daily_savings_usd = round(projected_export_revenue_usd + ev_shift_savings, 2)
    estimated_co2_avoided_kg = round(exportable_battery_kwh * _PEAK_CO2_KG_PER_KWH, 2)

    hitl_reasons: list[str] = []
    if validated.min_reserve_pct < settings.hitl_battery_reserve_threshold_pct:
        hitl_reasons.append(
            f"reserve floor ({validated.min_reserve_pct}%) is below default 25% safety threshold"
        )
    if exportable_battery_kwh > settings.hitl_export_kwh_threshold:
        hitl_reasons.append(
            f"planned export ({exportable_battery_kwh} kWh) exceeds "
            f"{settings.hitl_export_kwh_threshold} kWh auto-approval limit"
        )

    return ArbitrageSimulationOutput(
        ev_charge_needed_kwh=ev_charge_needed_kwh,
        ev_charge_cost_usd=ev_charge_cost_usd,
        exportable_battery_kwh=exportable_battery_kwh,
        projected_export_revenue_usd=projected_export_revenue_usd,
        net_daily_savings_usd=net_daily_savings_usd,
        estimated_co2_avoided_kg=estimated_co2_avoided_kg,
        requires_hitl_approval=bool(hitl_reasons),
        hitl_reason="; ".join(hitl_reasons) if hitl_reasons else None,
    ).model_dump()
