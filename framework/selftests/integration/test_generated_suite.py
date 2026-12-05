"""The framework scaffold and the runner, exercised with real pytest + Playwright."""

from __future__ import annotations

from pathlib import Path

import pytest

from crawlerama.automation.generator import write_scaffold
from crawlerama.automation.runner import run_suite
from crawlerama.models import Credentials
from tests.conftest import DEMO_PASSWORD, DEMO_USERNAME, LOGIN_PAGE_SOURCE, TEST_MODULE_SOURCE

pytestmark = pytest.mark.browser


@pytest.fixture
def project(tmp_path: Path, demo_site: str) -> Path:
    project_dir = tmp_path / "automation"
    write_scaffold(project_dir, demo_site)
    (project_dir / "pages" / "login_page.py").write_text(LOGIN_PAGE_SOURCE)
    (project_dir / "tests" / "test_shop.py").write_text(TEST_MODULE_SOURCE)
    return project_dir


async def test_suite_runs_and_results_map_to_scenarios(project: Path, demo_site: str) -> None:
    summary = await run_suite(
        project,
        base_url=demo_site,
        credentials=Credentials(username=DEMO_USERNAME, password=DEMO_PASSWORD),
        headed=False,
        timeout_seconds=120,
    )

    outcomes = {result.scenario_id: result.outcome for result in summary.results}
    expected = {"TS-001": "passed", "TS-002": "passed", "TS-003": "failed"}
    assert outcomes == expected, summary.log_tail
    assert (summary.total, summary.passed, summary.failed) == (3, 2, 1)
    assert summary.exit_code == 1
    assert summary.report_available
    assert (project / "reports" / "pytest.log").is_file()
    assert any((project / "reports" / "artifacts").rglob("trace.zip"))


async def test_missing_credentials_are_explained(project: Path, demo_site: str) -> None:
    summary = await run_suite(
        project, base_url=demo_site, credentials=None, headed=False, timeout_seconds=120
    )

    # Only the signed-out test can run; the others stop with an instruction, not a stack trace.
    assert (summary.passed, summary.errors) == (1, 2)
    assert "Set APP_USERNAME and APP_PASSWORD" in summary.log_tail
