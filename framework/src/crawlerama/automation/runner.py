"""Runs a generated suite with pytest in its own process and reads back the results."""

from __future__ import annotations

import asyncio
import os
import shutil
import sys
import xml.etree.ElementTree as ET
from pathlib import Path

from crawlerama.models import Credentials, ExecutionSummary, TestResult, utc_now

_LOG_TAIL_CHARS = 12_000


def reports_dir(project: str) -> str:
    """Where a project's results go, relative to the automation root."""
    return f"reports/{project}"


def html_report_file(project: str) -> str:
    return f"{reports_dir(project)}/report.html"


async def run_suite(
    suite_dir: Path,
    project: str,
    *,
    base_url: str,
    credentials: Credentials | None,
    headed: bool,
    timeout_seconds: int,
) -> ExecutionSummary:
    """Run one project's tests from the automation root; its reports are replaced."""
    reports = reports_dir(project)
    junit_file = f"{reports}/junit.xml"
    shutil.rmtree(suite_dir / reports, ignore_errors=True)
    (suite_dir / reports).mkdir(parents=True)

    command = [
        sys.executable,
        "-m",
        "pytest",
        f"tests/{project}",
        f"--junitxml={junit_file}",
        f"--html={html_report_file(project)}",
        "--self-contained-html",
        "--tracing=retain-on-failure",
        "--screenshot=only-on-failure",
        f"--output={reports}/artifacts",
        "-p",
        "no:cacheprovider",
    ]
    if headed:
        command.append("--headed")

    started_at = utc_now()
    process = await asyncio.create_subprocess_exec(
        *command,
        cwd=suite_dir,
        env=_suite_environment(project, base_url, credentials),
        stdout=asyncio.subprocess.PIPE,
        stderr=asyncio.subprocess.STDOUT,
    )
    try:
        output, _ = await asyncio.wait_for(process.communicate(), timeout=timeout_seconds)
        log = output.decode(errors="replace")
    except TimeoutError:
        process.kill()
        await process.wait()
        log = f"The test run was stopped after exceeding {timeout_seconds} seconds."
    except asyncio.CancelledError:
        process.kill()
        await process.wait()
        raise

    (suite_dir / reports / "pytest.log").write_text(log, encoding="utf-8")
    results = parse_junit(suite_dir / junit_file)
    return ExecutionSummary(
        started_at=started_at,
        finished_at=utc_now(),
        exit_code=process.returncode if process.returncode is not None else -1,
        total=len(results),
        passed=sum(result.outcome == "passed" for result in results),
        failed=sum(result.outcome == "failed" for result in results),
        errors=sum(result.outcome == "error" for result in results),
        skipped=sum(result.outcome == "skipped" for result in results),
        results=results,
        report_available=(suite_dir / html_report_file(project)).is_file(),
        log_tail=log[-_LOG_TAIL_CHARS:],
    )


def _suite_environment(
    project: str, base_url: str, credentials: Credentials | None
) -> dict[str, str]:
    # The suite has no use for Crawlerama's own settings, so they are not passed on.
    environment = {
        key: value
        for key, value in os.environ.items()
        if not key.startswith(("ANTHROPIC_", "CRAWLERAMA_"))
    }
    # The project's own variables win over anything general in the suite's settings.
    prefix = project.upper()
    environment[f"{prefix}_BASE_URL"] = base_url
    environment["PYTHONDONTWRITEBYTECODE"] = "1"
    if credentials is not None:
        environment[f"{prefix}_USERNAME"] = credentials.username
        environment[f"{prefix}_PASSWORD"] = credentials.password
    return environment


def parse_junit(path: Path) -> list[TestResult]:
    """Read pytest's JUnit XML. A missing or unreadable file means no test reported a result."""
    if not path.is_file():
        return []
    try:
        root = ET.parse(path).getroot()
    except ET.ParseError:
        return []

    results = []
    for case in root.iter("testcase"):
        outcome, message = "passed", ""
        for tag in ("failure", "error", "skipped"):
            node = case.find(tag)
            if node is not None:
                outcome = "failed" if tag == "failure" else tag
                message = (node.get("message") or node.text or "").strip()[:2000]
                break
        scenario_id = next(
            (
                prop.get("value", "")
                for prop in case.iter("property")
                if prop.get("name") == "scenario_id"
            ),
            "",
        )
        results.append(
            TestResult(
                name=case.get("name", ""),
                module=case.get("classname", ""),
                scenario_id=scenario_id,
                outcome=outcome,
                duration=float(case.get("time") or 0),
                message=message,
            )
        )
    return results
