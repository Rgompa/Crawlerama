"""Builds a standalone pytest + Playwright project from the approved scenarios."""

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
# Stored without the leading dot so packaging tools do not drop them.
_DOTFILES = {"gitignore": ".gitignore", "env.example": ".env.example"}
_BASE_URL_TOKEN = "__BASE_URL__"
_FRAMEWORK_FILES_SHOWN_TO_MODEL = ("config/settings.py", "pages/base_page.py", "conftest.py")

_ALLOWED_PATH = re.compile(r"^(pages/[a-z][a-z0-9_]*_page|tests/test_[a-z0-9_]+)\.py$")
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
    suite: GeneratedSuite, *, scenario_ids: list[str], login_required: bool
) -> list[str]:
    """Return every reason the suite cannot be used as it is; empty means it is acceptable."""
    problems: list[str] = []
    seen_paths: set[str] = set()
    automated: list[str] = []
    for file in suite.files:
        if not _ALLOWED_PATH.fullmatch(file.path) or file.path == "pages/base_page.py":
            problems.append(
                f"{file.path}: not an allowed path. Use pages/<name>_page.py or "
                "tests/test_<feature>.py, and do not replace framework files."
            )
            continue
        if file.path in seen_paths:
            problems.append(f"{file.path}: appears more than once.")
        seen_paths.add(file.path)
        try:
            ast.parse(file.content, filename=file.path)
        except SyntaxError as error:
            problems.append(f"{file.path}: syntax error on line {error.lineno}: {error.msg}.")
        if file.path.startswith("tests/"):
            automated.extend(_SCENARIO_MARK.findall(file.content))

    for scenario_id in scenario_ids:
        count = automated.count(scenario_id)
        if count != 1:
            problems.append(
                f"Scenario {scenario_id} is automated by {count} tests; it must be exactly one."
            )
    for unknown in sorted(set(automated) - set(scenario_ids)):
        problems.append(f"A test is marked with {unknown}, which is not an approved scenario.")
    if not any(path.startswith("tests/") for path in seen_paths):
        problems.append("No test modules were produced.")
    if login_required:
        login = next((f for f in suite.files if f.path == "pages/login_page.py"), None)
        if login is None or "class LoginPage(" not in login.content:
            problems.append("pages/login_page.py with a LoginPage class is required.")
    return problems


class ScriptGenerator:
    def __init__(self, ai: AIClient, settings: Settings) -> None:
        self._ai = ai
        self._settings = settings

    async def generate(
        self,
        *,
        start_url: str,
        crawl: CrawlResult,
        scenarios: list[Scenario],
        project_dir: Path,
        emit: Emit,
    ) -> tuple[list[str], str]:
        """Write the project into ``project_dir``; return its file list and the model's notes."""
        base_url = origin_of(start_url)
        login_required = crawl.login_status == "succeeded"
        prompt = build_prompt(base_url, crawl, scenarios)
        scenario_ids = [scenario.id for scenario in scenarios]

        suite = await self._request(prompt)
        problems = validate_suite(suite, scenario_ids=scenario_ids, login_required=login_required)
        if problems:
            emit(f"First draft had {len(problems)} problem(s); asking for a corrected version.")
            suite = await self._request(_correction_prompt(prompt, suite, problems))
            problems = validate_suite(
                suite, scenario_ids=scenario_ids, login_required=login_required
            )
        if problems:
            raise GenerationError("The generated suite is not usable: " + " ".join(problems))

        return await write_suite(project_dir, base_url, suite, emit), suite.notes

    async def _request(self, prompt: str) -> GeneratedSuite:
        return await self._ai.generate(
            system=SCRIPT_SYSTEM,
            prompt=prompt,
            schema=GeneratedSuite,
            effort=self._settings.generation_effort,
        )


async def write_suite(
    project_dir: Path, base_url: str, suite: GeneratedSuite, emit: Emit
) -> list[str]:
    """Write a validated suite on top of a fresh scaffold, format it, and list the project."""
    write_scaffold(project_dir, base_url)
    for file in suite.files:
        target = project_dir / file.path
        target.parent.mkdir(parents=True, exist_ok=True)
        target.write_text(file.content, encoding="utf-8")
    emit(f"Wrote {len(suite.files)} generated file(s).")

    remaining = await _format_and_lint(project_dir)
    emit(
        "Formatted with ruff; lint is clean."
        if remaining == 0
        else f"Formatted with ruff; {remaining} lint finding(s) remain for manual review."
    )
    return list_project_files(project_dir)


def write_scaffold(project_dir: Path, base_url: str) -> None:
    """Replace ``project_dir`` with a fresh copy of the framework files."""
    if project_dir.exists():
        shutil.rmtree(project_dir)
    for source in sorted(TEMPLATE_DIR.rglob("*")):
        if source.is_dir() or "__pycache__" in source.parts:
            continue
        relative = source.relative_to(TEMPLATE_DIR)
        target = project_dir / relative.with_name(_DOTFILES.get(relative.name, relative.name))
        target.parent.mkdir(parents=True, exist_ok=True)
        text = source.read_text(encoding="utf-8").replace(_BASE_URL_TOKEN, base_url)
        target.write_text(text, encoding="utf-8")


def list_project_files(project_dir: Path) -> list[str]:
    skipped = {"reports", "__pycache__", ".pytest_cache", ".ruff_cache"}
    return sorted(
        path.relative_to(project_dir).as_posix()
        for path in project_dir.rglob("*")
        if path.is_file() and not skipped.intersection(path.relative_to(project_dir).parts)
    )


def build_prompt(base_url: str, crawl: CrawlResult, scenarios: list[Scenario]) -> str:
    approved = [scenario.model_dump(exclude={"status"}) for scenario in scenarios]
    framework = "\n\n".join(
        f"### {name}\n```python\n{(TEMPLATE_DIR / name).read_text(encoding='utf-8')}```"
        for name in _FRAMEWORK_FILES_SHOWN_TO_MODEL
    ).replace(_BASE_URL_TOKEN, base_url)
    return (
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


async def _format_and_lint(project_dir: Path) -> int:
    """Apply ruff formatting and safe fixes; return the number of findings left."""
    for arguments in (["format", "--quiet", "."], ["check", "--fix", "--quiet", "."]):
        await _ruff(project_dir, arguments)
    output = await _ruff(project_dir, ["check", "--output-format", "concise", "--quiet", "."])
    return sum(1 for line in output.splitlines() if re.match(r"^\S+:\d+:\d+:", line))


async def _ruff(project_dir: Path, arguments: list[str]) -> str:
    process = await asyncio.create_subprocess_exec(
        sys.executable,
        "-m",
        "ruff",
        *arguments,
        cwd=project_dir,
        stdout=asyncio.subprocess.PIPE,
        stderr=asyncio.subprocess.STDOUT,
    )
    stdout, _ = await process.communicate()
    return stdout.decode(errors="replace")
