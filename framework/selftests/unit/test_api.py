"""Drives the whole workflow through the HTTP API with the slow parts replaced by fakes."""

from __future__ import annotations

import time
from collections.abc import Iterator
from pathlib import Path
from typing import Any

import pytest
from fastapi.testclient import TestClient

from crawlerama.ai import AIError
from crawlerama.api.app import create_app
from crawlerama.automation.generator import list_project_files, write_scaffold
from crawlerama.config import Settings
from crawlerama.models import CrawlResult, ExecutionSummary, Scenario, TestResult, utc_now
from crawlerama.services.pipeline import Services


class _Fakes:
    def __init__(self, crawl: CrawlResult, scenarios: list[Scenario]) -> None:
        self._crawl = crawl
        self._scenarios = scenarios
        self.calls: dict[str, dict[str, Any]] = {}
        self.fail_exploration = False

    def services(self) -> Services:
        return Services(
            explore=self._explore,
            plan_scenarios=self._plan,
            generate_scripts=self._generate,
            run_suite=self._run,
        )

    async def _explore(self, **kwargs: Any) -> CrawlResult:
        self.calls["explore"] = kwargs
        if self.fail_exploration:
            raise AIError("Claude is not configured.")
        kwargs["emit"]("Opened the start page")
        return self._crawl

    async def _plan(self, crawl: CrawlResult) -> list[Scenario]:
        return [scenario.model_copy() for scenario in self._scenarios]

    async def _generate(self, **kwargs: Any) -> tuple[list[str], str]:
        self.calls["generate"] = kwargs
        write_scaffold(kwargs["suite_dir"], kwargs["project"], "https://app.test")
        files = list_project_files(kwargs["suite_dir"], kwargs["project"])
        return files, "Assumed the dashboard heading."

    async def _run(self, suite_dir: Path, project: str, **kwargs: Any) -> ExecutionSummary:
        self.calls["run"] = {**kwargs, "project": project}
        result = TestResult(name="test_one", scenario_id="TS-001", outcome="passed")
        return ExecutionSummary(
            started_at=utc_now(), finished_at=utc_now(), exit_code=0, total=1, passed=1,
            results=[result],
        )  # fmt: skip


@pytest.fixture
def fakes(sample_crawl: CrawlResult, sample_scenarios: list[Scenario]) -> _Fakes:
    return _Fakes(sample_crawl, sample_scenarios)


@pytest.fixture
def client(settings: Settings, fakes: _Fakes) -> Iterator[TestClient]:
    with TestClient(create_app(settings, fakes.services())) as test_client:
        yield test_client


def _wait_for(client: TestClient, run_id: str, status: str) -> dict[str, Any]:
    deadline = time.monotonic() + 5
    while time.monotonic() < deadline:
        run = client.get(f"/api/runs/{run_id}").json()
        if run["status"] == status:
            return run
        time.sleep(0.02)
    raise AssertionError(f"run never reached {status}; last status {run['status']}")


def _start(client: TestClient, **overrides: Any) -> str:
    body = {"url": "https://app.test/start", "authorized": True, **overrides}
    response = client.post("/api/runs", json=body)
    assert response.status_code == 201, response.text
    return response.json()["id"]


def test_full_workflow(client: TestClient, fakes: _Fakes, settings: Settings) -> None:
    run_id = _start(client, username="demo", password="s3cret!", max_pages=7)
    run = _wait_for(client, run_id, "awaiting_review")

    assert fakes.calls["explore"]["max_pages"] == 7
    assert fakes.calls["explore"]["credentials"].password == "s3cret!"
    assert [page["id"] for page in run["crawl"]["pages"]] == ["P1"]
    assert "snapshot" not in run["crawl"]["pages"][0]
    assert [s["status"] for s in run["scenarios"]] == ["pending", "pending"]

    # Scripts cannot be generated until every scenario has a decision.
    assert client.post(f"/api/runs/{run_id}/generate").status_code == 409

    patched = client.patch(
        f"/api/runs/{run_id}/scenarios/TS-002", json={"status": "rejected", "title": "Bad login"}
    ).json()
    assert patched["scenarios"][1]["status"] == "rejected"
    assert patched["scenarios"][1]["title"] == "Bad login"
    client.post(f"/api/runs/{run_id}/scenarios/decide-pending", json={"status": "approved"})

    assert client.post(f"/api/runs/{run_id}/generate").status_code == 202
    run = _wait_for(client, run_id, "scripts_ready")
    assert [s.id for s in fakes.calls["generate"]["scenarios"]] == ["TS-001"]
    assert run["project"] == "app"  # derived from the URL
    assert fakes.calls["generate"]["project"] == "app"
    assert "tests/app/conftest.py" in run["generated_files"]
    assert run["generation_notes"] == "Assumed the dashboard heading."

    source = client.get(f"/api/runs/{run_id}/files/pages/base_page.py")
    assert source.status_code == 200 and "class BasePage" in source.text
    assert client.get(f"/api/runs/{run_id}/files/../run.json").status_code == 404

    assert client.post(f"/api/runs/{run_id}/execute", json={"headed": True}).status_code == 202
    run = _wait_for(client, run_id, "executed")
    assert run["execution"]["passed"] == 1
    assert fakes.calls["run"]["base_url"] == "https://app.test"
    assert fakes.calls["run"]["project"] == "app"
    assert fakes.calls["run"]["credentials"].username == "demo"
    assert fakes.calls["run"]["headed"] is True

    # The password must never reach the disk.
    saved = (settings.workspace_dir / "runs" / run_id / "run.json").read_text()
    assert "s3cret!" not in saved

    assert client.delete(f"/api/runs/{run_id}").status_code == 204
    assert client.get(f"/api/runs/{run_id}").status_code == 404
    assert client.get("/api/runs").json() == []


def test_failed_exploration_is_reported(client: TestClient, fakes: _Fakes) -> None:
    fakes.fail_exploration = True

    run = _wait_for(client, _start(client), "failed")

    assert run["error"] == "Claude is not configured."
    assert run["events"][-1]["level"] == "error"


@pytest.mark.parametrize(
    "overrides",
    [
        {"authorized": False},
        {"url": "ftp://app.test"},
        {"url": "not a url"},
        {"username": "demo"},
        {"max_pages": 0},
        {"max_pages": 999},
        {"project": "Not Valid"},
        {"project": "class"},
    ],
)
def test_invalid_requests_are_rejected(client: TestClient, overrides: dict[str, Any]) -> None:
    body = {"url": "https://app.test", "authorized": True, **overrides}

    assert client.post("/api/runs", json=body).status_code == 422


def test_credentials_are_requested_again_after_a_restart(settings: Settings, fakes: _Fakes) -> None:
    with TestClient(create_app(settings, fakes.services())) as first:
        run_id = _start(first, username="demo", password="s3cret!")
        _wait_for(first, run_id, "awaiting_review")
        first.post(f"/api/runs/{run_id}/scenarios/decide-pending", json={"status": "approved"})
        first.post(f"/api/runs/{run_id}/generate")
        _wait_for(first, run_id, "scripts_ready")

    with TestClient(create_app(settings, fakes.services())) as second:
        assert second.get(f"/api/runs/{run_id}").json()["needs_credentials"] is True
        assert second.post(f"/api/runs/{run_id}/execute", json={}).status_code == 409
        body = {"username": "demo", "password": "s3cret!"}
        assert second.post(f"/api/runs/{run_id}/execute", json=body).status_code == 202
        _wait_for(second, run_id, "executed")


def test_requests_for_other_hosts_are_refused(client: TestClient) -> None:
    assert client.get("/api/runs", headers={"host": "evil.example"}).status_code == 400


def test_frontend_is_served(client: TestClient) -> None:
    response = client.get("/")

    assert response.status_code == 200
    assert "Crawlerama" in response.text
