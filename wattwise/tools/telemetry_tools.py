"""Synthetic telemetry, utility TOU tariff, and grid forecast tools for WattWise."""

from __future__ import annotations

from typing import Any

from pydantic import ValidationError

from wattwise.tools.schemas import (
    HomeEnergyTelemetryInput,
    HomeEnergyTelemetryOutput,
    SolarGridForecastInput,
    SolarGridForecastOutput,
    TariffWindow,
    ToolErrorResponse,
    UtilityTariffInput,
    UtilityTariffOutput,
)

# Strictly synthetic home fixtures (no real customer or internal data)
_SYNTHETIC_HOMES: dict[str, dict[str, Any]] = {
    "home-sunnyvale-01": {
        "solar_generation_kw": 5.4,
        "home_load_kw": 2.1,
        "battery_soc_pct": 86.0,
        "battery_capacity_kwh": 27.0,
        "ev_soc_pct": 42.0,
        "ev_capacity_kwh": 75.0,
        "ev_plugged_in": True,
        "thermostat_temp_f": 72.0,
        "thermostat_setpoint_f": 72.0,
    },
    "home-austin-02": {
        "solar_generation_kw": 6.8,
        "home_load_kw": 4.3,
        "battery_soc_pct": 64.0,
        "battery_capacity_kwh": 13.5,
        "ev_soc_pct": 55.0,
        "ev_capacity_kwh": 82.0,
        "ev_plugged_in": True,
        "thermostat_temp_f": 74.0,
        "thermostat_setpoint_f": 73.0,
    },
}

_SYNTHETIC_TARIFFS: dict[str, list[TariffWindow]] = {
    "EV2-A": [
        TariffWindow(
            period_name="super_off_peak",
            start_hour=0,
            end_hour=6,
            import_rate_usd_per_kwh=0.14,
            export_credit_usd_per_kwh=0.06,
        ),
        TariffWindow(
            period_name="off_peak",
            start_hour=6,
            end_hour=15,
            import_rate_usd_per_kwh=0.28,
            export_credit_usd_per_kwh=0.12,
        ),
        TariffWindow(
            period_name="mid_peak",
            start_hour=15,
            end_hour=16,
            import_rate_usd_per_kwh=0.42,
            export_credit_usd_per_kwh=0.22,
        ),
        TariffWindow(
            period_name="peak",
            start_hour=16,
            end_hour=21,
            import_rate_usd_per_kwh=0.62,
            export_credit_usd_per_kwh=0.58,
        ),
        TariffWindow(
            period_name="off_peak",
            start_hour=21,
            end_hour=24,
            import_rate_usd_per_kwh=0.28,
            export_credit_usd_per_kwh=0.12,
        ),
    ],
    "TOU-D-PRIME": [
        TariffWindow(
            period_name="super_off_peak",
            start_hour=0,
            end_hour=8,
            import_rate_usd_per_kwh=0.16,
            export_credit_usd_per_kwh=0.08,
        ),
        TariffWindow(
            period_name="off_peak",
            start_hour=8,
            end_hour=16,
            import_rate_usd_per_kwh=0.24,
            export_credit_usd_per_kwh=0.11,
        ),
        TariffWindow(
            period_name="peak",
            start_hour=16,
            end_hour=21,
            import_rate_usd_per_kwh=0.56,
            export_credit_usd_per_kwh=0.49,
        ),
        TariffWindow(
            period_name="off_peak",
            start_hour=21,
            end_hour=24,
            import_rate_usd_per_kwh=0.24,
            export_credit_usd_per_kwh=0.11,
        ),
    ],
}

_SYNTHETIC_FORECASTS: dict[str, dict[str, Any]] = {
    "CA-BAY": {
        "expected_solar_kwh": 34.5,
        "grid_flex_alert_active": True,
        "flex_alert_window": "17:00-20:00",
        "flex_export_bonus_usd_per_kwh": 1.25,
        "weather_summary": "Clear afternoon skies, 91F high; CAISO Flex Alert active 5pm-8pm.",
    },
    "TX-ERCOT": {
        "expected_solar_kwh": 38.0,
        "grid_flex_alert_active": True,
        "flex_alert_window": "16:00-19:00",
        "flex_export_bonus_usd_per_kwh": 1.50,
        "weather_summary": "Sunny and hot, 98F high; ERCOT Conservation Appeal 4pm-7pm.",
    },
    "NY-ISO": {
        "expected_solar_kwh": 18.2,
        "grid_flex_alert_active": False,
        "flex_alert_window": None,
        "flex_export_bonus_usd_per_kwh": 0.0,
        "weather_summary": "Partly cloudy, 74F high; normal grid conditions.",
    },
}


def fetch_home_energy_telemetry(home_id: str) -> dict[str, Any]:
    """Fetch live synthetic solar, home battery, EV, and thermostat telemetry for a home.

    Use this tool before planning any arbitrage schedule or issuing device commands so
    decisions are grounded in actual state-of-charge (SoC) and indoor temperature.

    Args:
        home_id: Synthetic home identifier matching ``^home-[a-z0-9-]+$``
            (supported demo homes: ``home-sunnyvale-01``, ``home-austin-02``).

    Returns:
        A validated dictionary matching ``HomeEnergyTelemetryOutput`` on success, or a
        ``ToolErrorResponse`` containing recovery instructions if the home ID is unknown
        or malformed.
    """
    try:
        validated = HomeEnergyTelemetryInput(home_id=home_id)
    except ValidationError as exc:
        return ToolErrorResponse(
            error_code="INVALID_HOME_ID",
            message=f"Home ID '{home_id}' failed schema validation: {exc.errors()[0]['msg']}",
            recovery_instructions=(
                "Use a valid synthetic home ID matching 'home-<city>-<nn>', such as "
                "'home-sunnyvale-01' or 'home-austin-02', and retry fetch_home_energy_telemetry."
            ),
        ).model_dump()

    fixture = _SYNTHETIC_HOMES.get(validated.home_id)
    if not fixture:
        available = ", ".join(sorted(_SYNTHETIC_HOMES.keys()))
        return ToolErrorResponse(
            error_code="HOME_NOT_FOUND",
            message=f"No telemetry stream registered for '{validated.home_id}'.",
            recovery_instructions=(
                f"Ask the homeowner to confirm their home_id or retry with one of the "
                f"available synthetic demo homes: {available}."
            ),
        ).model_dump()

    return HomeEnergyTelemetryOutput(home_id=validated.home_id, **fixture).model_dump()


def get_utility_tou_tariff_schedule(
    utility_plan_id: str,
    day_type: str = "weekday",
) -> dict[str, Any]:
    """Retrieve the utility Time-of-Use (TOU) import and export rate schedule.

    Returns hourly import prices and export credits in USD/kWh so the planner can
    shift EV charging to super-off-peak windows and export battery power during peak rates.

    Args:
        utility_plan_id: Tariff plan identifier (e.g., ``EV2-A`` or ``TOU-D-PRIME``).
        day_type: Either ``weekday`` or ``weekend`` (defaults to ``weekday``).

    Returns:
        A validated dictionary matching ``UtilityTariffOutput`` on success, or a
        ``ToolErrorResponse`` with available tariff plans on error.
    """
    try:
        validated = UtilityTariffInput(
            utility_plan_id=utility_plan_id.upper(),
            day_type=day_type.lower(),  # type: ignore[arg-type]
        )
    except ValidationError as exc:
        return ToolErrorResponse(
            error_code="INVALID_TARIFF_REQUEST",
            message=f"Tariff query validation failed: {exc.errors()[0]['msg']}",
            recovery_instructions=(
                "Pass utility_plan_id as uppercase alphanumeric (e.g. 'EV2-A' or "
                "'TOU-D-PRIME') and day_type as 'weekday' or 'weekend'."
            ),
        ).model_dump()

    windows = _SYNTHETIC_TARIFFS.get(validated.utility_plan_id)
    if not windows:
        available = ", ".join(sorted(_SYNTHETIC_TARIFFS.keys()))
        return ToolErrorResponse(
            error_code="TARIFF_PLAN_NOT_FOUND",
            message=f"Utility plan '{validated.utility_plan_id}' is not in the catalog.",
            recovery_instructions=(
                f"Retry get_utility_tou_tariff_schedule using one of the supported "
                f"synthetic plans: {available}."
            ),
        ).model_dump()

    return UtilityTariffOutput(
        utility_plan_id=validated.utility_plan_id,
        day_type=validated.day_type,
        windows=windows,
    ).model_dump()


def get_solar_and_grid_alert_forecast(
    region_code: str,
    horizon_hours: int = 24,
) -> dict[str, Any]:
    """Fetch expected rooftop solar production and active utility Flex Alert bonuses.

    Call this alongside tariff lookups to detect high-value demand-response events
    where exporting stored battery energy earns bonus credits per kWh.

    Args:
        region_code: Synthetic grid region code (``CA-BAY``, ``TX-ERCOT``, or ``NY-ISO``).
        horizon_hours: Number of hours ahead to forecast (1 to 48, default 24).

    Returns:
        A validated ``SolarGridForecastOutput`` dict, or a ``ToolErrorResponse`` with
        supported region codes and bounds.
    """
    try:
        validated = SolarGridForecastInput(
            region_code=region_code.upper(),
            horizon_hours=horizon_hours,
        )
    except ValidationError as exc:
        return ToolErrorResponse(
            error_code="INVALID_FORECAST_REQUEST",
            message=f"Forecast request validation failed: {exc.errors()[0]['msg']}",
            recovery_instructions=(
                "Provide region_code like 'CA-BAY', 'TX-ERCOT', or 'NY-ISO' and "
                "horizon_hours between 1 and 48."
            ),
        ).model_dump()

    forecast = _SYNTHETIC_FORECASTS.get(validated.region_code)
    if not forecast:
        available = ", ".join(sorted(_SYNTHETIC_FORECASTS.keys()))
        return ToolErrorResponse(
            error_code="REGION_NOT_FOUND",
            message=f"Grid region '{validated.region_code}' is not supported.",
            recovery_instructions=(
                f"Retry get_solar_and_grid_alert_forecast with one of: {available}."
            ),
        ).model_dump()

    scale = validated.horizon_hours / 24.0
    return SolarGridForecastOutput(
        region_code=validated.region_code,
        horizon_hours=validated.horizon_hours,
        expected_solar_kwh=round(forecast["expected_solar_kwh"] * scale, 2),
        grid_flex_alert_active=forecast["grid_flex_alert_active"],
        flex_alert_window=forecast["flex_alert_window"],
        flex_export_bonus_usd_per_kwh=forecast["flex_export_bonus_usd_per_kwh"],
        weather_summary=forecast["weather_summary"],
    ).model_dump()
