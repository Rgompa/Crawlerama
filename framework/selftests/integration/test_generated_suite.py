"""The framework scaffold and the runner, exercised with real pytest + Playwright."""

from __future__ import annotations

from pathlib import Path

import pytest

from crawlerama.automation.generator import write_scaffold
from crawlerama.automation.runner import run_suite
from crawlerama.models import Credentials
from selftests.conftest import DEMO_PASSWORD, DEMO_USERNAME, LOGIN_PAGE_SOURCE, TEST_MODULE_SOURCE

pytestmark = pytest.mark.browser


@pytest.fixture
def project(tmp_path: Path, demo_site: str) -> Path:
    """An automation root holding one project, "shop", written the way the generator does."""
    suite_dir = tmp_path / "automation"
    write_scaffold(suite_dir, "shop", demo_site)
    (suite_dir / "pages" / "shop" / "login_page.py").write_text(LOGIN_PAGE_SOURCE)
    feature_dir = suite_dir / "tests" / "shop" / "login"
    feature_dir.mkdir()
    (feature_dir / "__init__.py").touch()
    (feature_dir / "test_shop.py").write_text(TEST_MODULE_SOURCE)
    return suite_dir


async def test_suite_runs_and_results_map_to_scenarios(project: Path, demo_site: str) -> None:
    summary = await run_suite(
        project,
        "shop",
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
    assert (project / "reports" / "shop" / "pytest.log").is_file()
    assert any((project / "reports" / "shop" / "artifacts").rglob("trace.zip"))


async def test_missing_credentials_are_explained(project: Path, demo_site: str) -> None:
    summary = await run_suite(
        project, "shop", base_url=demo_site, credentials=None, headed=False, timeout_seconds=120
    )

    # Only the signed-out test can run; the others stop with an instruction, not a stack trace.
    assert (summary.passed, summary.errors) == (1, 2)
    assert "Set SHOP_USERNAME and SHOP_PASSWORD" in summary.log_tail
