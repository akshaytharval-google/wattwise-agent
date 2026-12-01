"""Application configuration for WattWise loaded from environment variables."""

from functools import lru_cache

from pydantic import Field
from pydantic_settings import BaseSettings, SettingsConfigDict


class Settings(BaseSettings):
    """Typed runtime configuration for WattWise."""

    model_config = SettingsConfigDict(
        env_file=".env",
        env_file_encoding="utf-8",
        extra="ignore",
    )

    # Model routing: fast model for triage/telemetry/control, reasoning model for arbitrage planning
    fast_model: str = Field(
        default="gemini-2.5-flash",
        alias="WATTWISE_FAST_MODEL",
        description="Low-latency Gemini model for routing, telemetry lookup, and tool execution.",
    )
    reasoning_model: str = Field(
        default="gemini-2.5-pro",
        alias="WATTWISE_REASONING_MODEL",
        description="High-reasoning Gemini model for multi-constraint arbitrage optimization.",
    )

    # Secret Manager / GCP
    use_secret_manager: bool = Field(default=False, alias="USE_SECRET_MANAGER")
    gcp_project_id: str | None = Field(default=None, alias="GCP_PROJECT_ID")
    google_api_key_secret_name: str = Field(
        default="wattwise-gemini-api-key",
        alias="GOOGLE_API_KEY_SECRET_NAME",
    )

    # Persistent session & memory stores
    session_db_url: str = Field(
        default="sqlite+aiosqlite:///./data/wattwise_sessions.db",
        alias="WATTWISE_SESSION_DB_URL",
    )
    memory_db_path: str = Field(
        default="./data/wattwise_memory.db",
        alias="WATTWISE_MEMORY_DB_PATH",
    )

    # Context compaction settings
    compaction_interval: int = Field(default=6, alias="WATTWISE_COMPACTION_INTERVAL")
    compaction_overlap_size: int = Field(default=2, alias="WATTWISE_COMPACTION_OVERLAP_SIZE")
    max_history_tokens: int = Field(default=12000, alias="WATTWISE_MAX_HISTORY_TOKENS")

    # Safety invariants (policy guardrails)
    hard_battery_reserve_floor_pct: float = 10.0
    hitl_battery_reserve_threshold_pct: float = 25.0
    hitl_export_kwh_threshold: float = 10.0
    thermostat_hard_min_f: float = 60.0
    thermostat_hard_max_f: float = 82.0
    default_comfort_min_f: float = 68.0
    default_comfort_max_f: float = 75.0

    # Observability & PII redaction
    log_level: str = Field(default="INFO", alias="WATTWISE_LOG_LEVEL")
    enable_otel_console: bool = Field(default=False, alias="WATTWISE_ENABLE_OTEL_CONSOLE")
    otel_exporter_otlp_endpoint: str | None = Field(
        default=None,
        alias="OTEL_EXPORTER_OTLP_ENDPOINT",
    )
    use_cloud_dlp: bool = Field(default=False, alias="USE_CLOUD_DLP")


@lru_cache(maxsize=1)
def get_settings() -> Settings:
    """Return cached application settings."""
    return Settings()
