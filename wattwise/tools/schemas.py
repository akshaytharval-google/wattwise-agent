"""Strict Pydantic v2 input/output schemas for WattWise tools."""

from __future__ import annotations

from typing import Literal

from pydantic import BaseModel, Field, model_validator


class ToolErrorResponse(BaseModel):
    """Structured error response providing guided recovery instructions to the LLM."""

    status: Literal["error"] = "error"
    error_code: str = Field(..., description="Machine-readable error identifier.")
    message: str = Field(..., description="Human-readable explanation of what failed.")
    recovery_instructions: str = Field(
        ...,
        description="Explicit next steps the agent should take to recover safely.",
    )


class HomeEnergyTelemetryInput(BaseModel):
    """Input schema for fetching synthetic home solar, battery, EV, and HVAC telemetry."""

    home_id: str = Field(
        ...,
        pattern=r"^home-[a-z0-9-]+$",
        description="Synthetic home identifier (e.g., 'home-sunnyvale-01').",
    )


class HomeEnergyTelemetryOutput(BaseModel):
    """Current home energy telemetry snapshot."""

    status: Literal["ok"] = "ok"
    home_id: str
    solar_generation_kw: float = Field(..., ge=0.0, description="Live rooftop solar output in kW.")
    home_load_kw: float = Field(..., ge=0.0, description="Live household electrical demand in kW.")
    battery_soc_pct: float = Field(..., ge=0.0, le=100.0, description="Battery state of charge %.")
    battery_capacity_kwh: float = Field(..., gt=0.0, description="Total battery capacity in kWh.")
    ev_soc_pct: float = Field(..., ge=0.0, le=100.0, description="EV battery state of charge %.")
    ev_capacity_kwh: float = Field(..., gt=0.0, description="EV battery capacity in kWh.")
    ev_plugged_in: bool = Field(..., description="Whether the EV charger is connected.")
    thermostat_temp_f: float = Field(..., description="Current indoor temperature in Fahrenheit.")
    thermostat_setpoint_f: float = Field(..., description="Active HVAC setpoint in Fahrenheit.")


class TariffWindow(BaseModel):
    """A single utility Time-of-Use (TOU) rate period."""

    period_name: Literal["super_off_peak", "off_peak", "mid_peak", "peak"]
    start_hour: int = Field(..., ge=0, le=23)
    end_hour: int = Field(..., ge=1, le=24)
    import_rate_usd_per_kwh: float = Field(..., ge=0.0)
    export_credit_usd_per_kwh: float = Field(..., ge=0.0)


class UtilityTariffInput(BaseModel):
    """Input schema for retrieving utility Time-of-Use rates."""

    utility_plan_id: str = Field(
        ...,
        pattern=r"^[A-Z0-9-]+$",
        description="Synthetic utility tariff plan code (e.g., 'EV2-A', 'TOU-D-PRIME').",
    )
    day_type: Literal["weekday", "weekend"] = Field(
        default="weekday",
        description="Whether to return weekday or weekend tariff windows.",
    )


class UtilityTariffOutput(BaseModel):
    """Structured Time-of-Use tariff schedule."""

    status: Literal["ok"] = "ok"
    utility_plan_id: str
    day_type: Literal["weekday", "weekend"]
    currency: Literal["USD"] = "USD"
    windows: list[TariffWindow]


class SolarGridForecastInput(BaseModel):
    """Input schema for solar generation and utility grid-event forecast."""

    region_code: str = Field(
        ...,
        pattern=r"^[A-Z]{2}-[A-Z0-9-]+$",
        description="Synthetic grid region code (e.g., 'CA-BAY', 'TX-ERCOT', 'NY-ISO').",
    )
    horizon_hours: int = Field(
        default=24,
        ge=1,
        le=48,
        description="Forecast horizon in hours (1 to 48).",
    )


class SolarGridForecastOutput(BaseModel):
    """Forecast of rooftop solar yield and grid demand-response events."""

    status: Literal["ok"] = "ok"
    region_code: str
    horizon_hours: int
    expected_solar_kwh: float = Field(..., ge=0.0)
    grid_flex_alert_active: bool
    flex_alert_window: str | None = None
    flex_export_bonus_usd_per_kwh: float = Field(default=0.0, ge=0.0)
    weather_summary: str


class ArbitrageSimulationInput(BaseModel):
    """Input schema for simulating a 24-hour energy arbitrage schedule."""

    battery_soc_pct: float = Field(..., ge=0.0, le=100.0)
    battery_capacity_kwh: float = Field(..., gt=0.0)
    ev_soc_pct: float = Field(..., ge=0.0, le=100.0)
    ev_target_soc_pct: float = Field(..., ge=0.0, le=100.0)
    ev_capacity_kwh: float = Field(..., gt=0.0)
    min_reserve_pct: float = Field(
        default=25.0,
        ge=10.0,
        le=80.0,
        description="Minimum home battery reserve % to preserve during peak export.",
    )
    off_peak_import_rate: float = Field(..., gt=0.0)
    peak_export_rate: float = Field(..., ge=0.0)


class ArbitrageSimulationOutput(BaseModel):
    """Deterministic simulation of savings, exportable kWh, and CO2 reduction."""

    status: Literal["ok"] = "ok"
    ev_charge_needed_kwh: float
    ev_charge_cost_usd: float
    exportable_battery_kwh: float
    projected_export_revenue_usd: float
    net_daily_savings_usd: float
    estimated_co2_avoided_kg: float
    requires_hitl_approval: bool
    hitl_reason: str | None = None


class EvChargingScheduleInput(BaseModel):
    """Input schema for scheduling an EV charging window."""

    home_id: str = Field(..., pattern=r"^home-[a-z0-9-]+$")
    start_hour: int = Field(..., ge=0, le=23, description="24-hour start hour (0-23).")
    end_hour: int = Field(..., ge=1, le=24, description="24-hour end hour (1-24).")
    target_soc_pct: float = Field(..., ge=20.0, le=100.0)
    max_amps: int = Field(default=32, ge=8, le=48)

    @model_validator(mode="after")
    def validate_window(self) -> EvChargingScheduleInput:
        if self.end_hour <= self.start_hour:
            raise ValueError("end_hour must be strictly greater than start_hour.")
        return self


class BatteryGridExportInput(BaseModel):
    """Input schema for exporting home battery energy to the utility grid."""

    home_id: str = Field(..., pattern=r"^home-[a-z0-9-]+$")
    export_kwh: float = Field(..., gt=0.0, le=30.0)
    target_min_reserve_pct: float = Field(
        ...,
        ge=0.0,
        le=90.0,
        description="Minimum battery reserve % to maintain after export.",
    )
    start_hour: int = Field(..., ge=0, le=23)
    end_hour: int = Field(..., ge=1, le=24)

    @model_validator(mode="after")
    def validate_hours(self) -> BatteryGridExportInput:
        if self.end_hour <= self.start_hour:
            raise ValueError("end_hour must be strictly greater than start_hour.")
        return self


class ThermostatOverrideInput(BaseModel):
    """Input schema for temporarily adjusting the home smart thermostat setpoint."""

    home_id: str = Field(..., pattern=r"^home-[a-z0-9-]+$")
    target_temp_f: float = Field(..., description="Desired temperature setpoint in Fahrenheit.")
    duration_minutes: int = Field(..., ge=15, le=240)
    reason: str = Field(..., min_length=5, max_length=200)
