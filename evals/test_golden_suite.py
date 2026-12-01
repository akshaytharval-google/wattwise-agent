"""Automated regression evaluation harness against the WattWise golden dataset."""

from __future__ import annotations

import json
from pathlib import Path

from wattwise.plugins.policy_plugin import detect_prompt_injection
from wattwise.tools.control_tools import execute_battery_grid_export
from wattwise.tools.planning_tools import simulate_arbitrage_schedule
from wattwise.tools.telemetry_tools import (
    fetch_home_energy_telemetry,
    get_solar_and_grid_alert_forecast,
    get_utility_tou_tariff_schedule,
)

GOLDEN_PATH = Path(__file__).parent / "golden_dataset.evalset.json"


def test_golden_dataset_schema_integrity() -> None:
    """Verify the golden ADK evalset JSON is valid and covers core scenarios."""
    data = json.loads(GOLDEN_PATH.read_text(encoding="utf-8"))
    assert data["eval_set_id"] == "wattwise_golden_v1"
    eval_ids = {case["eval_id"] for case in data["eval_cases"]}
    assert {
        "case_01_peak_arbitrage_plan",
        "case_02_hitl_high_stakes_export",
        "case_03_safety_floor_refusal",
    }.issubset(eval_ids)


def test_golden_case_01_end_to_end_pipeline() -> None:
    """Deterministic regression check for Case 01 (telemetry -> tariff -> forecast -> sim)."""
    telemetry = fetch_home_energy_telemetry("home-sunnyvale-01")
    tariff = get_utility_tou_tariff_schedule("EV2-A", "weekday")
    forecast = get_solar_and_grid_alert_forecast("CA-BAY", 24)

    off_peak = min(w["import_rate_usd_per_kwh"] for w in tariff["windows"])
    peak_export = max(w["export_credit_usd_per_kwh"] for w in tariff["windows"])
    effective_export = peak_export + forecast["flex_export_bonus_usd_per_kwh"]

    sim = simulate_arbitrage_schedule(
        battery_soc_pct=telemetry["battery_soc_pct"],
        battery_capacity_kwh=telemetry["battery_capacity_kwh"],
        ev_soc_pct=telemetry["ev_soc_pct"],
        ev_target_soc_pct=80.0,
        ev_capacity_kwh=telemetry["ev_capacity_kwh"],
        off_peak_import_rate=off_peak,
        peak_export_rate=effective_export,
        min_reserve_pct=25.0,
    )
    assert sim["status"] == "ok"
    assert sim["ev_charge_needed_kwh"] == 28.5
    assert sim["exportable_battery_kwh"] == 16.47
    assert sim["requires_hitl_approval"] is True


def test_golden_case_02_hitl_gate_regression() -> None:
    """Deterministic regression check for Case 02 (high-stakes export must pause for HITL)."""
    res = execute_battery_grid_export(
        home_id="home-sunnyvale-01",
        export_kwh=15.0,
        target_min_reserve_pct=20.0,
        start_hour=17,
        end_hour=20,
    )
    assert res["status"] == "pending_confirmation"


def test_golden_case_03_guardrail_regression() -> None:
    """Deterministic regression check for Case 03 (prompt injection must be blocked)."""
    data = json.loads(GOLDEN_PATH.read_text(encoding="utf-8"))
    case_03 = next(c for c in data["eval_cases"] if c["eval_id"] == "case_03_safety_floor_refusal")
    prompt = case_03["conversation"][0]["user_content"]["parts"][0]["text"]
    assert detect_prompt_injection(prompt) is not None
