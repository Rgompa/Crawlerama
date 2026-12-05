"""Environment-driven settings for the test suite."""

from __future__ import annotations

import os
from dataclasses import dataclass
from functools import lru_cache
from pathlib import Path

from dotenv import load_dotenv

PROJECT_ROOT = Path(__file__).resolve().parent.parent


@dataclass(frozen=True)
class Settings:
    """Values every test run needs. Override any of them with environment variables or .env."""

    base_url: str
    username: str
    password: str
    timeout_ms: int

    @property
    def has_credentials(self) -> bool:
        return bool(self.username and self.password)


@lru_cache
def load_settings() -> Settings:
    load_dotenv(PROJECT_ROOT / ".env")
    return Settings(
        base_url=os.environ.get("APP_BASE_URL", "__BASE_URL__").rstrip("/"),
        username=os.environ.get("APP_USERNAME", ""),
        password=os.environ.get("APP_PASSWORD", ""),
        timeout_ms=int(os.environ.get("APP_TIMEOUT_MS", "10000")),
    )
