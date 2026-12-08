"""SquillaChat application settings (pydantic-settings)."""

from __future__ import annotations

import os
from pathlib import Path

from pydantic_settings import BaseSettings, SettingsConfigDict


class Settings(BaseSettings):
    model_config = SettingsConfigDict(env_prefix="OPENSQUILLA_", extra="ignore")

    data_dir: Path = Path("/var/lib/opensquilla")
    host: str = "0.0.0.0"
    port: int = 18791
    auth_mode: str = "token"  # "token" or "none"
    auth_token: str = ""
    # Probe / polling defaults
    default_poll_interval_sec: int = 900
    probe_concurrency: int = 5
    probe_timeout_sec: int = 10
    history_retention_days: int = 30
    anthropic_version_default: str = "2023-06-01"

    @property
    def db_path(self) -> Path:
        return self.data_dir / "squillachat.db"

    @property
    def media_dir(self) -> Path:
        return self.data_dir / "media" / "images"

    def ensure_dirs(self) -> None:
        self.data_dir.mkdir(parents=True, exist_ok=True)
        self.media_dir.mkdir(parents=True, exist_ok=True)


def load_settings() -> Settings:
    s = Settings(_env_file=os.environ.get("OPENSQUILLA_ENV_FILE", None))  # type: ignore[call-arg]
    s.ensure_dirs()
    return s


SETTINGS = load_settings()
