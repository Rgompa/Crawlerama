"""Builds pytest + Playwright automation suites from approved scenarios.

Every application under test is a project. All projects share one automation root, and each
has its own sub-folder in every area of it:

    config/<project>/            environment defaults, list of generated files
    data/<project>/              test data, one JSON file per feature
    pages/<project>/             page objects
    tests/<project>/<feature>/   tests, in one sub-folder per feature
    reports/<project>/           results of the last run

``validate_suite`` enforces that layout on everything a model produces, so generating for
one project can never touch another.
"""

from __future__ import annotations

import ast
import asyncio
import json
import re
import shutil
import sys
from collections.abc import Callable
from pathlib import Path

from pydantic import BaseModel

from crawlerama.ai import AIClient
from crawlerama.ai.prompts import SCRIPT_SYSTEM
from crawlerama.config import Settings
from crawlerama.crawler.browser import origin_of
from crawlerama.crawler.formatting import render_crawl
from crawlerama.models import CrawlResult, Scenario

TEMPLATE_DIR = Path(__file__).parent / "templates"
# Files every project shares, copied to the automation root.
SHARED_TEMPLATES = TEMPLATE_DIR / "shared"
# Becomes tests/<project>/conftest.py: the project's fixtures.
PROJECT_CONFTEST = TEMPLATE_DIR / "project" / "conftest.py"
SUITE_DIRS = ("config", "data", "pages", "tests")
_SHARED_FILES_LISTED = (
    "config/settings.py",
    "data/__init__.py",
    "pages/base_page.py",
    "tests/conftest.py",
)


def environment_file(project: str) -> str:
    return f"config/{project}/environment.json"


def manifest_file(project: str) -> str:
    """Lists the files the generator wrote for a project, so the next generation replaces
    exactly those and leaves anything written by hand alone."""
    return f"config/{project}/generated_files.json"


def _allowed_path(project: str) -> re.Pattern[str]:
    name = re.escape(project)
    return re.compile(
        rf"^(pages/{name}/[a-z][a-z0-9_]*_page\.py"
        rf"|tests/{name}/[a-z][a-z0-9_]*/test_[a-z0-9_]+\.py"
        rf"|data/{name}/[a-z][a-z0-9_]*\.json)$"
    )


_SCENARIO_MARK = re.compile(r"mark\.scenario\(\s*[\"']([^\"']+)[\"']")

Emit = Callable[[str], None]


class GenerationError(RuntimeError):
    """The model did not produce a usable suite."""


class GeneratedFile(BaseModel):
    path: str
    content: str


class GeneratedSuite(BaseModel):
    files: list[GeneratedFile]
    notes: str


def validate_suite(
    suite: GeneratedSuite, *, project: str, scenario_ids: list[str], login_required: bool
) -> list[str]:
    """Return every reason the suite cannot be used as it is; empty means it is acceptable."""
    allowed = _allowed_path(project)
    tests_prefix = f"tests/{project}/"
    login_page = f"pages/{project}/login_page.py"
    problems: list[str] = []
    seen_paths: set[str] = set()
    automated: list[str] = []
    for file in suite.files:
        if not allowed.fullmatch(file.path):
            problems.append(
                f"{file.path}: not an allowed path. Use pages/{project}/<name>_page.py, "
                f"tests/{project}/<feature>/test_<name>.py or data/{project}/<name>.json."
            )
            continue
        if file.path in seen_paths:
            problems.append(f"{file.path}: appears more than once.")
        seen_paths.add(file.path)
        if file.path.endswith(".json"):
            try:
                json.loads(file.content)
            except json.JSONDecodeError as error:
                problems.append(f"{file.path}: invalid JSON on line {error.lineno}: {error.msg}.")
            continue
        try:
            ast.parse(file.content, filename=file.path)
        except SyntaxError as error:
            problems.append(f"{file.path}: syntax error on line {error.lineno}: {error.msg}.")
        if file.path.startswith(tests_prefix):
            automated.extend(_SCENARIO_MARK.findall(file.content))

    for scenario_id in scenario_ids:
        count = automated.count(scenario_id)
        if count != 1:
            problems.append(
                f"Scenario {scenario_id} is automated by {count} tests; it must be exactly one."
            )
    for unknown in sorted(set(automated) - set(scenario_ids)):
        problems.append(f"A test is marked with {unknown}, which is not an approved scenario.")
    if not any(path.startswith(tests_prefix) for path in seen_paths):
        problems.append("No test modules were produced.")
    if login_required:
        login = next((f for f in suite.files if f.path == login_page), None)
        if login is None or "class LoginPage(" not in login.content:
            problems.append(f"{login_page} with a LoginPage class is required.")
    return problems


class ScriptGenerator:
    """Asks the Claude API for the suite (``api`` driver)."""

    def __init__(self, ai: AIClient, settings: Settings) -> None:
        self._ai = ai
        self._settings = settings

    async def generate(
        self,
        *,
        start_url: str,
        project: str,
        crawl: CrawlResult,
        scenarios: list[Scenario],
        suite_dir: Path,
        emit: Emit,
    ) -> tuple[list[str], str]:
        """Write the project's suite under ``suite_dir``; return its files and the notes."""
        base_url = origin_of(start_url)
        prompt = build_prompt(project, base_url, crawl, scenarios)
        requirements = {
            "project": project,
            "scenario_ids": [scenario.id for scenario in scenarios],
            "login_required": crawl.login_status == "succeeded",
        }

        suite = await self._request(prompt)
        problems = validate_suite(suite, **requirements)
        if problems:
            emit(f"First draft had {len(problems)} problem(s); asking for a corrected version.")
            suite = await self._request(_correction_prompt(prompt, suite, problems))
            problems = validate_suite(suite, **requirements)
        if problems:
            raise GenerationError("The generated suite is not usable: " + " ".join(problems))

        return await write_suite(suite_dir, project, base_url, suite, emit), suite.notes

    async def _request(self, prompt: str) -> GeneratedSuite:
        return await self._ai.generate(
            system=SCRIPT_SYSTEM,
            prompt=prompt,
            schema=GeneratedSuite,
            effort=self._settings.generation_effort,
        )


async def write_suite(
    suite_dir: Path, project: str, base_url: str, suite: GeneratedSuite, emit: Emit
) -> list[str]:
    """Write a validated suite into its project's folders, format it, and list its files."""
    write_scaffold(suite_dir, project, base_url)
    _remove_previous_generation(suite_dir, project)
    for file in suite.files:
        target = suite_dir / file.path
        target.parent.mkdir(parents=True, exist_ok=True)
        if file.path.endswith(".py"):
            # Every folder is a package, so equal module names in two features coexist.
            (target.parent / "__init__.py").touch()
        target.write_text(file.content, encoding="utf-8")
    manifest = sorted(file.path for file in suite.files)
    (suite_dir / manifest_file(project)).write_text(json.dumps(manifest, indent=2) + "\n", "utf-8")
    emit(f"Wrote {len(suite.files)} generated file(s) for project {project}.")

    remaining = await _format_and_lint(suite_dir, project)
    emit(
        "Formatted with ruff; lint is clean."
        if remaining == 0
        else f"Formatted with ruff; {remaining} lint finding(s) remain for manual review."
    )
    return list_project_files(suite_dir, project)


def write_scaffold(suite_dir: Path, project: str, base_url: str) -> None:
    """Make sure the shared files and the project's folders exist; record ``base_url``.

    Existing files are never overwritten, so local changes to them survive.
    """
    for source in sorted(SHARED_TEMPLATES.rglob("*")):
        if source.is_dir() or "__pycache__" in source.parts:
            continue
        relative = source.relative_to(SHARED_TEMPLATES)
        # Stored without its dot so that packaging and git do not treat it as their own.
        target = suite_dir / (".gitignore" if relative.name == "gitignore" else relative)
        _write_if_missing(target, source.read_text(encoding="utf-8"))

    for directory in SUITE_DIRS:
        (suite_dir / directory / project).mkdir(parents=True, exist_ok=True)
    _write_if_missing(suite_dir / "pages" / project / "__init__.py", "")
    _write_if_missing(suite_dir / "tests" / project / "__init__.py", "")
    _write_if_missing(
        suite_dir / "tests" / project / "conftest.py",
        PROJECT_CONFTEST.read_text(encoding="utf-8"),
    )

    environment_path = suite_dir / environment_file(project)
    environment = {"timeout_ms": 10_000}
    if environment_path.is_file():
        environment = json.loads(environment_path.read_text(encoding="utf-8"))
    environment["base_url"] = base_url
    environment_path.write_text(json.dumps(environment, indent=2) + "\n", encoding="utf-8")


def _write_if_missing(target: Path, content: str) -> None:
    if not target.exists():
        target.parent.mkdir(parents=True, exist_ok=True)
        target.write_text(content, encoding="utf-8")


def _remove_previous_generation(suite_dir: Path, project: str) -> None:
    manifest_path = suite_dir / manifest_file(project)
    if not manifest_path.is_file():
        return
    allowed = _allowed_path(project)
    for relative in json.loads(manifest_path.read_text(encoding="utf-8")):
        # The manifest is a file on disk; only ever delete paths the generator could have
        # written for this project.
        if isinstance(relative, str) and allowed.fullmatch(relative):
            (suite_dir / relative).unlink(missing_ok=True)
    project_tests = suite_dir / "tests" / project
    for feature_dir in (path for path in project_tests.iterdir() if path.is_dir()):
        # A feature folder left with nothing but its package marker is removed with it.
        if {path.name for path in feature_dir.iterdir()} <= {"__init__.py", "__pycache__"}:
            shutil.rmtree(feature_dir)


def list_project_files(suite_dir: Path, project: str) -> list[str]:
    """A project's files plus the shared ones its code builds on, relative to the root."""
    own = (
        path.relative_to(suite_dir).as_posix()
        for directory in SUITE_DIRS
        for path in (suite_dir / directory / project).rglob("*")
        if path.is_file() and "__pycache__" not in path.parts
    )
    shared = (name for name in _SHARED_FILES_LISTED if (suite_dir / name).is_file())
    return sorted({*own, *shared})


def build_prompt(project: str, base_url: str, crawl: CrawlResult, scenarios: list[Scenario]) -> str:
    approved = [scenario.model_dump(exclude={"status"}) for scenario in scenarios]
    existing = {
        "config/settings.py": SHARED_TEMPLATES / "config" / "settings.py",
        "data/__init__.py": SHARED_TEMPLATES / "data" / "__init__.py",
        "pages/base_page.py": SHARED_TEMPLATES / "pages" / "base_page.py",
        f"tests/{project}/conftest.py": PROJECT_CONFTEST,
    }
    framework = "\n\n".join(
        f"### {name}\n```python\n{source.read_text(encoding='utf-8')}```"
        for name, source in existing.items()
    )
    return (
        f"# Project\n{project}\n\n"
        f"# Base URL\n{base_url}\n\n"
        f"# Approved scenarios to automate\n```json\n{json.dumps(approved, indent=2)}\n```\n\n"
        f"# Exploration results\n{render_crawl(crawl)}\n\n"
        f"# Existing framework files\n{framework}"
    )


def _correction_prompt(prompt: str, suite: GeneratedSuite, problems: list[str]) -> str:
    listed = "\n".join(f"- {problem}" for problem in problems)
    return (
        f"{prompt}\n\n# Your previous attempt\n```json\n{suite.model_dump_json(indent=2)}\n```\n\n"
        f"# Problems found in it\n{listed}\n\n"
        "Return the complete, corrected set of files."
    )


async def _format_and_lint(suite_dir: Path, project: str) -> int:
    """Apply ruff formatting and safe fixes to one project; return the findings left."""
    targets = [f"{directory}/{project}" for directory in SUITE_DIRS]
    for arguments in (["format", "--quiet"], ["check", "--fix", "--quiet"]):
        await _ruff(suite_dir, [*arguments, *targets])
    output = await _ruff(suite_dir, ["check", "--output-format", "concise", "--quiet", *targets])
    return sum(1 for line in output.splitlines() if re.match(r"^\S+:\d+:\d+:", line))


async def _ruff(suite_dir: Path, arguments: list[str]) -> str:
    process = await asyncio.create_subprocess_exec(
        sys.executable,
        "-m",
        "ruff",
        *arguments,
        cwd=suite_dir,
        stdout=asyncio.subprocess.PIPE,
        stderr=asyncio.subprocess.STDOUT,
    )
    stdout, _ = await process.communicate()
    return stdout.decode(errors="replace")
