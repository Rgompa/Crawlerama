"""Request bodies and response shapes for the HTTP API."""

from __future__ import annotations

from typing import Any, Literal
from urllib.parse import urlsplit

from pydantic import BaseModel, Field, field_validator, model_validator

from crawlerama.models import Credentials, Run, ScenarioStatus, is_valid_project_name


class _CredentialFields(BaseModel):
    username: str = ""
    password: str = ""

    @model_validator(mode="after")
    def _both_or_neither(self) -> _CredentialFields:
        if bool(self.username) != bool(self.password):
            raise ValueError("Provide both a username and a password, or neither.")
        return self

    def credentials(self) -> Credentials | None:
        if not self.username:
            return None
        return Credentials(username=self.username, password=self.password)


class CreateRunRequest(_CredentialFields):
    url: str
    # Names the suite's folders; empty derives it from the URL.
    project: str = ""
    max_pages: int = Field(default=10, ge=1)
    show_browser: bool = False
    authorized: bool = False

    @field_validator("url")
    @classmethod
    def _http_url(cls, value: str) -> str:
        value = value.strip()
        parts = urlsplit(value)
        if parts.scheme not in {"http", "https"} or not parts.netloc:
            raise ValueError("Enter a full URL starting with http:// or https://.")
        return value

    @field_validator("project")
    @classmethod
    def _project_name(cls, value: str) -> str:
        value = value.strip().lower()
        if value and not is_valid_project_name(value):
            raise ValueError(
                "Use lower-case letters, digits and underscores, starting with a letter "
                "(at most 40 characters)."
            )
        return value

    @field_validator("authorized")
    @classmethod
    def _must_be_authorized(cls, value: bool) -> bool:
        if not value:
            raise ValueError("Confirm that you are authorized to test this application.")
        return value


class ScenarioPatch(BaseModel):
    status: ScenarioStatus | None = None
    title: str | None = Field(default=None, min_length=1)
    feature: str | None = None
    type: Literal["positive", "negative", "edge"] | None = None
    priority: Literal["high", "medium", "low"] | None = None
    preconditions: list[str] | None = None
    steps: list[str] | None = None
    expected_result: str | None = None


class BulkDecision(BaseModel):
    status: Literal[ScenarioStatus.APPROVED, ScenarioStatus.REJECTED]


class ExecuteRequest(_CredentialFields):
    headed: bool = False


def run_summary(run: Run) -> dict[str, Any]:
    return {
        "id": run.id,
        "url": run.url,
        "project": run.project,
        "status": run.status,
        "created_at": run.created_at,
        "updated_at": run.updated_at,
    }


def run_view(run: Run, *, needs_credentials: bool) -> dict[str, Any]:
    """The run as the UI needs it: everything except the bulky per-element page snapshots."""
    view = run.model_dump(exclude={"crawl"})
    view["needs_credentials"] = needs_credentials
    view["crawl"] = None
    if run.crawl is not None:
        view["crawl"] = {
            "app_summary": run.crawl.app_summary,
            "login_status": run.crawl.login_status,
            "pages": [
                {
                    **page.model_dump(exclude={"snapshot"}),
                    "element_count": len(page.snapshot.elements),
                }
                for page in run.crawl.pages
            ],
        }
    return view
