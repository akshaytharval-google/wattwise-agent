"""Secure secret management with Google Cloud Secret Manager and local env fallback."""

from __future__ import annotations

import os
from typing import Protocol

from wattwise.config.settings import Settings, get_settings


class SecretProvider(Protocol):
    """Protocol for secret retrieval backends."""

    def get_secret(self, secret_name: str, env_var_fallback: str | None = None) -> str | None:
        """Retrieve a secret value without logging or exposing plaintext."""


class SecretManagerProvider:
    """Fetches secrets from Google Cloud Secret Manager with local environment fallback."""

    def __init__(self, settings: Settings | None = None) -> None:
        self._settings = settings or get_settings()

    def get_secret(self, secret_name: str, env_var_fallback: str | None = None) -> str | None:
        """Return secret from GCP Secret Manager when enabled, otherwise from env vars."""
        if self._settings.use_secret_manager:
            if not self._settings.gcp_project_id:
                raise ValueError(
                    "GCP_PROJECT_ID must be set when USE_SECRET_MANAGER=true."
                )
            return self._fetch_from_gcp_secret_manager(
                project_id=self._settings.gcp_project_id,
                secret_name=secret_name,
            )

        if env_var_fallback:
            return os.getenv(env_var_fallback)
        return os.getenv(secret_name)

    @staticmethod
    def _fetch_from_gcp_secret_manager(
        project_id: str,
        secret_name: str,
        version: str = "latest",
    ) -> str:
        """Access the latest version of a secret in Google Cloud Secret Manager."""
        from google.cloud import secretmanager  # Lazy import so local dev works without gcp extras

        client = secretmanager.SecretManagerServiceClient()
        resource_name = f"projects/{project_id}/secrets/{secret_name}/versions/{version}"
        response = client.access_secret_version(request={"name": resource_name})
        return response.payload.data.decode("utf-8").strip()


def bootstrap_runtime_secrets(settings: Settings | None = None) -> bool:
    """Ensure GOOGLE_API_KEY is injected into the runtime environment securely.

    Returns True if a non-empty API key is available, False otherwise.
    Never logs the secret value.
    """
    cfg = settings or get_settings()
    if os.getenv("GOOGLE_API_KEY"):
        return True

    provider = SecretManagerProvider(cfg)
    api_key = provider.get_secret(
        secret_name=cfg.google_api_key_secret_name,
        env_var_fallback="GOOGLE_API_KEY",
    )
    if api_key:
        os.environ["GOOGLE_API_KEY"] = api_key
        return True
    return False
