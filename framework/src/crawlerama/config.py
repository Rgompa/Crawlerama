"""Application settings, read from the environment and an optional ``.env`` file."""

from __future__ import annotations

import os
from functools import lru_cache
from pathlib import Path
from typing import Literal

from dotenv import load_dotenv
from pydantic import AliasChoices, Field
from pydantic_settings import BaseSettings, SettingsConfigDict

from crawlerama.models import Credentials

Effort = Literal["low", "medium", "high", "xhigh", "max"]


class Settings(BaseSettings):
    """Runtime configuration. Every field can be overridden with ``CRAWLERAMA_<NAME>``."""

    model_config = SettingsConfigDict(env_prefix="CRAWLERAMA_", env_file=".env", extra="ignore")

    # Who does the thinking: "assistant" is a chat assistant connected through the MCP server
    # (no API key needed); "api" calls the Claude API directly from this application.
    driver: Literal["assistant", "api"] = "assistant"

    # Optional sign-in details for the application under test, for runs started from chat.
    app_username: str = Field(
        default="", validation_alias=AliasChoices("CRAWLERAMA_APP_USERNAME", "CRAWLER_USERNAME")
    )
    app_password: str = Field(
        default="", validation_alias=AliasChoices("CRAWLERAMA_APP_PASSWORD", "CRAWLER_PASSWORD")
    )

    model: str = "claude-fable-5-2"
    crawl_effort: Effort = "medium"
    generation_effort: Effort = "high"

    host: str = "127.0.0.1"
    port: int = 8000
    workspace_dir: Path = Path("workspace")
    # Root of the generated automation suites; every project gets its own sub-folder in
    # config/, data/, pages/, tests/ and reports/ below it.
    suite_dir: Path = Path("automation")

    default_max_pages: int = 10
    max_pages_limit: int = 50
    navigation_timeout_ms: int = 20_000
    test_timeout_seconds: int = 1800

    def saved_credentials(self, project: str) -> Credentials | None:
        """Sign-in details from the environment: the project's own, else the general ones.

        A project's own are ``<PROJECT>_USERNAME`` and ``<PROJECT>_PASSWORD``, for example
        ``SAUCEDEMO_USERNAME``, the same variables its generated suite reads.
        """
        prefix = project.upper()
        username = os.environ.get(f"{prefix}_USERNAME") or self.app_username
        password = os.environ.get(f"{prefix}_PASSWORD") or self.app_password
        if username and password:
            return Credentials(username=username, password=password)
        return None


@lru_cache
def get_settings() -> Settings:
    # The Anthropic SDK reads its credentials from the process environment, so
    # export .env there as well as into Settings.
    load_dotenv()
    return Settings()
