from __future__ import annotations

from pathlib import Path

from crawlerama.automation.generator import (
    GeneratedFile,
    GeneratedSuite,
    ScriptGenerator,
    list_project_files,
    validate_suite,
    write_scaffold,
)
from crawlerama.config import Settings
from crawlerama.models import CrawlResult, Scenario

GOOD_TEST = '''\
import pytest


@pytest.mark.scenario("TS-001")
def test_one(page):
    """One."""


@pytest.mark.scenario("TS-002")
def test_two(page):
    """Two."""
'''
LOGIN_PAGE = "from pages.base_page import BasePage\n\n\nclass LoginPage(BasePage):\n    pass\n"
IDS = ["TS-001", "TS-002"]


def _suite(**files: str) -> GeneratedSuite:
    return GeneratedSuite(
        files=[GeneratedFile(path=path, content=content) for path, content in files.items()],
        notes="",
    )


def test_a_complete_suite_is_accepted() -> None:
    suite = _suite(**{"tests/test_login.py": GOOD_TEST, "pages/login_page.py": LOGIN_PAGE})

    assert validate_suite(suite, scenario_ids=IDS, login_required=True) == []


def test_paths_outside_pages_and_tests_are_rejected() -> None:
    suite = _suite(
        **{
            "tests/test_login.py": GOOD_TEST,
            "conftest.py": "x = 1\n",
            "../evil_page.py": "x = 1\n",
            "pages/base_page.py": "x = 1\n",
        }
    )

    problems = validate_suite(suite, scenario_ids=IDS, login_required=False)

    assert len(problems) == 3
    assert all("not an allowed path" in problem for problem in problems)


def test_syntax_errors_and_scenario_coverage_are_reported() -> None:
    broken = 'import pytest\n\n@pytest.mark.scenario("TS-001")\ndef test_one(page):\n    return (\n'
    suite = _suite(**{"tests/test_login.py": broken})

    problems = validate_suite(suite, scenario_ids=IDS, login_required=True)

    assert any("syntax error" in problem for problem in problems)
    assert any("TS-002 is automated by 0 tests" in problem for problem in problems)
    assert any("login_page.py" in problem for problem in problems)


def test_unknown_scenario_ids_are_reported() -> None:
    extra = GOOD_TEST + '\n\n@pytest.mark.scenario("TS-099")\ndef test_three(page):\n    """3."""\n'

    problems = validate_suite(
        _suite(**{"tests/test_x.py": extra}), scenario_ids=IDS, login_required=False
    )

    assert problems == ["A test is marked with TS-099, which is not an approved scenario."]


def test_scaffold_is_a_complete_project(tmp_path: Path) -> None:
    project = tmp_path / "automation"
    (project / "stale").mkdir(parents=True)

    write_scaffold(project, "https://app.test")

    files = list_project_files(project)
    assert {
        ".env.example",
        ".gitignore",
        "README.md",
        "conftest.py",
        "config/settings.py",
        "pages/base_page.py",
        "pyproject.toml",
        "requirements.txt",
        "tests/__init__.py",
    } <= set(files)
    assert not (project / "stale").exists()
    assert "https://app.test" in (project / "config" / "settings.py").read_text()
    assert "__BASE_URL__" not in "".join((project / name).read_text() for name in files)


class _ScriptedAI:
    """Returns prepared suites in order and records the prompts it was given."""

    def __init__(self, *suites: GeneratedSuite) -> None:
        self._suites = list(suites)
        self.prompts: list[str] = []

    async def generate(self, *, prompt: str, **_: object) -> GeneratedSuite:
        self.prompts.append(prompt)
        return self._suites.pop(0)


async def test_generator_asks_for_a_correction_then_writes_formatted_files(
    tmp_path: Path,
    settings: Settings,
    sample_crawl: CrawlResult,
    sample_scenarios: list[Scenario],
) -> None:
    incomplete = _suite(**{"tests/test_login.py": "x=1\n"})
    unformatted = GOOD_TEST.replace("import pytest\n", "import os\nimport pytest\n")
    complete = _suite(**{"tests/test_login.py": unformatted, "pages/login_page.py": LOGIN_PAGE})
    ai = _ScriptedAI(incomplete, complete)
    events: list[str] = []

    files, _ = await ScriptGenerator(ai, settings).generate(  # type: ignore[arg-type]
        start_url="https://app.test/start",
        crawl=sample_crawl,
        scenarios=sample_scenarios,
        project_dir=tmp_path / "automation",
        emit=events.append,
    )

    assert "Problems found in it" in ai.prompts[1]
    assert {"tests/test_login.py", "pages/login_page.py", "conftest.py"} <= set(files)
    written = (tmp_path / "automation" / "tests" / "test_login.py").read_text()
    assert "import os" not in written  # ruff removed the unused import
    assert events[-1] == "Formatted with ruff; lint is clean."
