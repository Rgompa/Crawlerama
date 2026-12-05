"""Domain models shared by the crawler, the generators, the API and the store."""

from __future__ import annotations

import keyword
import re
from datetime import UTC, datetime
from enum import StrEnum
from typing import Literal
from urllib.parse import urlsplit

from pydantic import BaseModel, Field, model_validator


def utc_now() -> datetime:
    return datetime.now(UTC)


class Credentials(BaseModel):
    """Login details for the application under test. Held in memory only, never persisted."""

    username: str
    password: str


# --------------------------------------------------------------------------- crawl


class ElementInfo(BaseModel):
    """One visible interactive element, with every attribute useful for building a locator."""

    ref: str
    tag: str
    type: str = ""
    role: str = ""
    text: str = ""
    label: str = ""
    aria_label: str = ""
    placeholder: str = ""
    name: str = ""
    dom_id: str = ""
    test_id: str = ""
    href: str = ""
    options: list[str] = Field(default_factory=list)
    disabled: bool = False


class PageSnapshot(BaseModel):
    url: str
    title: str = ""
    headings: list[str] = Field(default_factory=list)
    text_excerpt: str = ""
    elements: list[ElementInfo] = Field(default_factory=list)
    truncated: bool = False


class PageRecord(BaseModel):
    """A page (or distinct view) the explorer chose to document."""

    id: str
    name: str
    url: str
    title: str = ""
    purpose: str
    features: list[str] = Field(default_factory=list)
    user_actions: list[str] = Field(default_factory=list)
    snapshot: PageSnapshot


class ActionRecord(BaseModel):
    """One browser action taken during exploration; lets generated code replay the same path."""

    step: int
    action: str
    detail: str
    url_before: str
    url_after: str
    element: ElementInfo | None = None


LoginStatus = Literal["not_required", "succeeded", "failed"]


class CrawlResult(BaseModel):
    app_summary: str = ""
    login_status: LoginStatus = "not_required"
    pages: list[PageRecord] = Field(default_factory=list)
    actions: list[ActionRecord] = Field(default_factory=list)


# ----------------------------------------------------------------------- scenarios


class ScenarioStatus(StrEnum):
    PENDING = "pending"
    APPROVED = "approved"
    REJECTED = "rejected"


class Scenario(BaseModel):
    id: str
    title: str
    feature: str
    type: Literal["positive", "negative", "edge"] = "positive"
    priority: Literal["high", "medium", "low"] = "medium"
    preconditions: list[str] = Field(default_factory=list)
    steps: list[str] = Field(default_factory=list)
    expected_result: str = ""
    pages: list[str] = Field(default_factory=list)
    status: ScenarioStatus = ScenarioStatus.PENDING


# ----------------------------------------------------------------------- execution


class TestResult(BaseModel):
    __test__ = False  # not a pytest test class

    name: str
    module: str = ""
    scenario_id: str = ""
    outcome: Literal["passed", "failed", "error", "skipped"]
    duration: float = 0.0
    message: str = ""


class ExecutionSummary(BaseModel):
    started_at: datetime
    finished_at: datetime
    exit_code: int
    total: int = 0
    passed: int = 0
    failed: int = 0
    errors: int = 0
    skipped: int = 0
    results: list[TestResult] = Field(default_factory=list)
    report_available: bool = False
    log_tail: str = ""


# ----------------------------------------------------------------------------- run


class RunStatus(StrEnum):
    CRAWLING = "crawling"
    GENERATING_SCENARIOS = "generating_scenarios"
    AWAITING_REVIEW = "awaiting_review"
    GENERATING_SCRIPTS = "generating_scripts"
    SCRIPTS_READY = "scripts_ready"
    EXECUTING = "executing"
    EXECUTED = "executed"
    FAILED = "failed"


BUSY_STATUSES = frozenset(
    {
        RunStatus.CRAWLING,
        RunStatus.GENERATING_SCENARIOS,
        RunStatus.GENERATING_SCRIPTS,
        RunStatus.EXECUTING,
    }
)


class RunEvent(BaseModel):
    at: datetime = Field(default_factory=utc_now)
    level: Literal["info", "warning", "error"] = "info"
    message: str


class Run(BaseModel):
    """Everything known about one end-to-end session, persisted as a single JSON document."""

    id: str
    created_at: datetime = Field(default_factory=utc_now)
    updated_at: datetime = Field(default_factory=utc_now)
    url: str
    # Names the sub-folder this application's suite lives in; see project_name_from_url.
    project: str = ""
    username: str = ""
    uses_login: bool = False
    max_pages: int = 10
    show_browser: bool = False
    driver: Literal["assistant", "api"] = "api"
    status: RunStatus = RunStatus.CRAWLING
    error: str = ""
    events: list[RunEvent] = Field(default_factory=list)
    crawl: CrawlResult | None = None
    scenarios: list[Scenario] = Field(default_factory=list)
    generated_files: list[str] = Field(default_factory=list)
    generation_notes: str = ""
    execution: ExecutionSummary | None = None

    @model_validator(mode="after")
    def _default_project(self) -> Run:
        if not self.project:
            self.project = project_name_from_url(self.url)
        return self


PROJECT_NAME_PATTERN = r"^[a-z][a-z0-9_]{0,39}$"


def is_valid_project_name(name: str) -> bool:
    """A project name is a folder name and a Python package name at once."""
    return bool(re.fullmatch(PROJECT_NAME_PATTERN, name)) and not keyword.iskeyword(name)


def project_name_from_url(url: str) -> str:
    """Derive a project name from a URL's host: https://www.saucedemo.com -> saucedemo."""
    host = (urlsplit(url).hostname or "").lower().removeprefix("www.")
    is_ip_address = bool(re.fullmatch(r"[0-9.]+", host)) or ":" in host
    labels = host.split(".")
    if not is_ip_address and len(labels) > 1:
        labels = labels[:-1]  # the top-level domain says nothing about the application
    name = re.sub(r"[^a-z0-9]+", "_", "_".join(labels)).strip("_")[:40].rstrip("_")
    if not name or name[0].isdigit():
        name = f"site_{name}"[:40].rstrip("_")
    return name if is_valid_project_name(name) else "site"
