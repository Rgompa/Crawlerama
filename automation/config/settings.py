"""Configuration for the automation suites, one set of values per project.

Defaults live in ``config/<project>/environment.json``. Environment variables (or a .env
file in this folder or its parent) override them, and are the only place credentials come
from. Variables are looked up per project first, for example ``SAUCEDEMO_USERNAME``, then
in their general form, ``APP_USERNAME``.
"""

from __future__ import annotations

import json
import os
from dataclasses import dataclass
from functools import lru_cache
from pathlib import Path

from dotenv import load_dotenv

AUTOMATION_ROOT = Path(__file__).resolve().parent.parent
CONFIG_DIR = AUTOMATION_ROOT / "config"
# Used by a project that has no variables of its own. The CRAWLERAMA_ names are the ones
# Crawlerama's own .env uses, so one .env serves both.
_GENERAL_USERNAME = ("APP_USERNAME", "CRAWLERAMA_APP_USERNAME", "CRAWLER_USERNAME")
_GENERAL_PASSWORD = ("APP_PASSWORD", "CRAWLERAMA_APP_PASSWORD", "CRAWLER_PASSWORD")


@dataclass(frozen=True)
class Settings:
    """Values a project's tests need."""

    project: str
    base_url: str
    username: str
    password: str
    timeout_ms: int

    @property
    def has_credentials(self) -> bool:
        return bool(self.username and self.password)


def _first_set(*names: str) -> str:
    return next((os.environ[name] for name in names if os.environ.get(name)), "")


@lru_cache
def load_settings(project: str) -> Settings:
    for folder in (AUTOMATION_ROOT, AUTOMATION_ROOT.parent):
        load_dotenv(folder / ".env")
    defaults = {}
    environment_file = CONFIG_DIR / project / "environment.json"
    if environment_file.is_file():
        defaults = json.loads(environment_file.read_text(encoding="utf-8"))
    prefix = project.upper()
    base_url = _first_set(f"{prefix}_BASE_URL", "APP_BASE_URL") or defaults.get("base_url", "")
    timeout = _first_set(f"{prefix}_TIMEOUT_MS", "APP_TIMEOUT_MS") or defaults.get("timeout_ms")
    return Settings(
        project=project,
        base_url=base_url.rstrip("/"),
        username=_first_set(f"{prefix}_USERNAME", *_GENERAL_USERNAME),
        password=_first_set(f"{prefix}_PASSWORD", *_GENERAL_PASSWORD),
        timeout_ms=int(timeout or 10_000),
    )
