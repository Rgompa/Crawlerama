from __future__ import annotations

import json
from pathlib import Path

import pytest

from crawlerama.automation.generator import (
    GeneratedFile,
    GeneratedSuite,
    ScriptGenerator,
    list_project_files,
    validate_suite,
    write_scaffold,
    write_suite,
)
from crawlerama.config import Settings
from crawlerama.models import CrawlResult, Scenario, project_name_from_url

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
    suite = _suite(
        **{"tests/shop/login/test_login.py": GOOD_TEST, "pages/shop/login_page.py": LOGIN_PAGE}
    )

    assert validate_suite(suite, project="shop", scenario_ids=IDS, login_required=True) == []


def test_paths_outside_the_projects_folders_are_rejected() -> None:
    suite = _suite(
        **{
            "tests/shop/login/test_login.py": GOOD_TEST,
            "conftest.py": "x = 1\n",
            "../evil_page.py": "x = 1\n",
            "pages/base_page.py": "x = 1\n",
            "pages/login_page.py": "x = 1\n",  # not in the project's folder
            "pages/other/login_page.py": "x = 1\n",  # another project's folder
            "tests/shop/test_flat.py": "x = 1\n",  # not in a feature folder
            "tests/shop/conftest.py": "x = 1\n",
            "config/shop/environment.json": "{}",
            "data/shop/users.yaml": "a: 1\n",
        }
    )

    problems = validate_suite(suite, project="shop", scenario_ids=IDS, login_required=False)

    assert len(problems) == 9
    assert all("not an allowed path" in problem for problem in problems)


def test_syntax_errors_and_scenario_coverage_are_reported() -> None:
    broken = 'import pytest\n\n@pytest.mark.scenario("TS-001")\ndef test_one(page):\n    return (\n'
    suite = _suite(**{"tests/shop/login/test_login.py": broken})

    problems = validate_suite(suite, project="shop", scenario_ids=IDS, login_required=True)

    assert any("syntax error" in problem for problem in problems)
    assert any("TS-002 is automated by 0 tests" in problem for problem in problems)
    assert any("login_page.py" in problem for problem in problems)


def test_unknown_scenario_ids_are_reported() -> None:
    extra = GOOD_TEST + '\n\n@pytest.mark.scenario("TS-099")\ndef test_three(page):\n    """3."""\n'

    problems = validate_suite(
        _suite(**{"tests/shop/login/test_x.py": extra}),
        project="shop",
        scenario_ids=IDS,
        login_required=False,
    )

    assert problems == ["A test is marked with TS-099, which is not an approved scenario."]


def test_data_files_must_be_valid_json() -> None:
    suite = _suite(**{"tests/shop/login/test_login.py": GOOD_TEST, "data/shop/login.json": "{oops"})

    problems = validate_suite(suite, project="shop", scenario_ids=IDS, login_required=False)

    assert len(problems) == 1 and "data/shop/login.json: invalid JSON" in problems[0]


def test_scaffold_creates_the_standard_layout_without_overwriting(tmp_path: Path) -> None:
    root = tmp_path / "suite"
    (root / "pages").mkdir(parents=True)
    (root / "pages" / "base_page.py").write_text("# customised by the team\n")
    (root / "README.md").write_text("mine\n")

    write_scaffold(root, "shop", "https://app.test")
    write_scaffold(root, "shop", "https://other.test")

    assert set(list_project_files(root, "shop")) == {
        "config/settings.py",
        "config/shop/environment.json",
        "data/__init__.py",
        "pages/base_page.py",
        "pages/shop/__init__.py",
        "tests/conftest.py",
        "tests/shop/__init__.py",
        "tests/shop/conftest.py",
    }
    for shared in ("pytest.ini", "ruff.toml", "requirements.txt", ".gitignore"):
        assert (root / shared).is_file()
    assert (root / "data" / "shop").is_dir()
    assert (root / "pages" / "base_page.py").read_text() == "# customised by the team\n"
    assert (root / "README.md").read_text() == "mine\n"
    environment = json.loads((root / "config" / "shop" / "environment.json").read_text())
    assert environment == {"timeout_ms": 10000, "base_url": "https://other.test"}


async def test_regeneration_replaces_generated_files_only(tmp_path: Path) -> None:
    root = tmp_path / "suite"
    first = _suite(
        **{
            "tests/shop/login/test_login.py": GOOD_TEST,
            "tests/shop/cart/test_cart.py": "x = 1\n",
            "pages/shop/login_page.py": LOGIN_PAGE,
            "data/shop/login.json": "{}",
        }
    )
    await write_suite(root, "shop", "https://app.test", first, lambda _: None)
    hand_written = root / "tests" / "shop" / "login" / "test_by_hand.py"
    hand_written.write_text("y = 2\n")

    second = _suite(**{"tests/shop/search/test_search.py": GOOD_TEST})
    files = await write_suite(root, "shop", "https://app.test", second, lambda _: None)

    assert "tests/shop/search/test_search.py" in files
    assert "tests/shop/search/__init__.py" in files
    assert hand_written.is_file()  # kept, with its feature folder
    assert not (root / "tests" / "shop" / "login" / "test_login.py").exists()
    assert not (root / "tests" / "shop" / "cart").exists()  # emptied feature folders go
    assert not (root / "pages" / "shop" / "login_page.py").exists()
    assert not (root / "data" / "shop" / "login.json").exists()
    manifest = json.loads((root / "config" / "shop" / "generated_files.json").read_text())
    assert manifest == ["tests/shop/search/test_search.py"]


async def test_projects_do_not_touch_each_other(tmp_path: Path) -> None:
    root = tmp_path / "suite"
    shop = _suite(
        **{"tests/shop/login/test_login.py": GOOD_TEST, "pages/shop/login_page.py": LOGIN_PAGE}
    )
    bank = _suite(**{"tests/bank/login/test_login.py": GOOD_TEST, "data/bank/login.json": "{}"})
    await write_suite(root, "shop", "https://shop.test", shop, lambda _: None)
    bank_files = await write_suite(root, "bank", "https://bank.test", bank, lambda _: None)

    # Regenerating one project leaves the other exactly as it was.
    await write_suite(root, "bank", "https://bank.test", bank, lambda _: None)

    assert (root / "tests" / "shop" / "login" / "test_login.py").is_file()
    assert (root / "pages" / "shop" / "login_page.py").is_file()
    assert not any("shop" in path for path in bank_files)
    urls = {
        name: json.loads((root / "config" / name / "environment.json").read_text())["base_url"]
        for name in ("shop", "bank")
    }
    assert urls == {"shop": "https://shop.test", "bank": "https://bank.test"}


@pytest.mark.parametrize(
    ("url", "expected"),
    [
        ("https://www.saucedemo.com/inventory.html", "saucedemo"),
        ("https://app.example.co/login", "app_example"),
        ("https://my-shop.example.com", "my_shop_example"),
        ("http://localhost:3000", "localhost"),
        ("http://127.0.0.1:8080/", "site_127_0_0_1"),
        ("https://123.io", "site_123"),
    ],
)
def test_project_names_are_derived_from_the_url(url: str, expected: str) -> None:
    assert project_name_from_url(url) == expected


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
    incomplete = _suite(**{"tests/shop/login/test_login.py": "x=1\n"})
    unformatted = GOOD_TEST.replace("import pytest\n", "import os\nimport pytest\n")
    complete = _suite(
        **{"tests/shop/login/test_login.py": unformatted, "pages/shop/login_page.py": LOGIN_PAGE}
    )
    ai = _ScriptedAI(incomplete, complete)
    events: list[str] = []

    files, _ = await ScriptGenerator(ai, settings).generate(  # type: ignore[arg-type]
        start_url="https://app.test/start",
        project="shop",
        crawl=sample_crawl,
        scenarios=sample_scenarios,
        suite_dir=tmp_path / "automation",
        emit=events.append,
    )

    assert "Problems found in it" in ai.prompts[1]
    assert {
        "tests/shop/login/test_login.py",
        "pages/shop/login_page.py",
        "tests/shop/conftest.py",
    } <= set(files)
    written = (tmp_path / "automation" / "tests" / "shop" / "login" / "test_login.py").read_text()
    assert "import os" not in written  # ruff removed the unused import
    assert events[-1] == "Formatted with ruff; lint is clean."
