"""The assistant-driven path: a chat assistant's tool calls, made here through the MCP server.

The MCP server runs as a real subprocess over stdio and auto-starts the web application, so
this covers the whole bridge. The 'assistant' is this test, making the calls a model would.
"""

from __future__ import annotations

import os
import re
import signal
import socket
import sys
from collections.abc import AsyncIterator, Awaitable, Callable
from contextlib import asynccontextmanager
from pathlib import Path

import httpx
import pytest
from mcp import ClientSession, StdioServerParameters
from mcp.client.stdio import stdio_client

from selftests.conftest import DEMO_PASSWORD, DEMO_USERNAME, LOGIN_PAGE_SOURCE, TEST_MODULE_SOURCE

pytestmark = pytest.mark.browser

Call = Callable[..., Awaitable[tuple[str, bool]]]


def _free_port() -> int:
    with socket.socket() as sock:
        sock.bind(("127.0.0.1", 0))
        return sock.getsockname()[1]


@asynccontextmanager
async def assistant(tmp_path: Path) -> AsyncIterator[Call]:
    """Connect to a fresh MCP server; entered inside the test so setup and teardown share a task."""
    port = _free_port()
    environment = {
        **{k: v for k, v in os.environ.items() if not k.startswith(("CRAWLER", "ANTHROPIC"))},
        "CRAWLERAMA_PORT": str(port),
        "CRAWLERAMA_WORKSPACE_DIR": str(tmp_path / "workspace"),
        "CRAWLERAMA_SUITE_DIR": str(tmp_path / "suite"),
        "CRAWLERAMA_APP_USERNAME": DEMO_USERNAME,
        "CRAWLERAMA_APP_PASSWORD": DEMO_PASSWORD,
    }
    parameters = StdioServerParameters(
        command=sys.executable,
        args=["-m", "crawlerama.mcp_server"],
        env=environment,
        cwd=str(tmp_path),  # no .env here, so only the variables above apply
    )
    async with stdio_client(parameters) as (read, write), ClientSession(read, write) as session:
        await session.initialize()

        async def _call(tool: str, **arguments: object) -> tuple[str, bool]:
            result = await session.call_tool(tool, arguments)
            return "\n".join(block.text for block in result.content), bool(result.is_error)

        _call.port = port  # type: ignore[attr-defined]
        try:
            yield _call
        finally:
            # The web application outlives the MCP server by design; stop it for the test.
            log = (tmp_path / "workspace" / "crawlerama.log").read_text()
            match = re.search(r"Started server process \[(\d+)\]", log)
            if match:
                os.kill(int(match.group(1)), signal.SIGTERM)


def _ref(text: str, marker: str) -> str:
    line = next(line for line in text.splitlines() if marker in line)
    return line.split("]")[0].lstrip("[")


SCENARIO = {
    "type": "positive",
    "priority": "high",
    "preconditions": [],
    "steps": ["Do it"],
    "expected_result": "It works.",
    "pages": ["P2", "P9"],
}


async def test_a_chat_assistant_can_drive_a_whole_run(tmp_path: Path, demo_site: str) -> None:
    async with assistant(tmp_path) as call:
        await _drive_a_whole_run(call, demo_site)


async def _drive_a_whole_run(call: Call, demo_site: str) -> None:
    # --- explore
    text, is_error = await call(
        "start_exploration", url=f"{demo_site}/index.html", max_pages=3, project="shop"
    )
    assert not is_error, text
    run_id = re.search(r"Run ([0-9a-f]{12})", text).group(1)
    assert "Credentials are available through the placeholders" in text
    assert "Current snapshot:" in text and "name=password" in text

    await call(
        "record_page", run_id=run_id, name="Sign in", purpose="p", features=["f"], user_actions=[]
    )
    text, is_error = await call(
        "type_text", run_id=run_id, ref=_ref(text, "name=username"), text="{{PASSWORD}}"
    )
    assert is_error and "only works in a password field" in text

    text, _ = await call("get_run", run_id=run_id)
    await call("type_text", run_id=run_id, ref=_ref(text, "name=username"), text="{{USERNAME}}")
    text, is_error = await call(
        "type_text",
        run_id=run_id,
        ref=_ref(text, "name=password"),
        text="{{PASSWORD}}",
        press_enter=True,
    )
    assert not is_error and "dashboard.html" in text and DEMO_PASSWORD not in text
    await call(
        "record_page", run_id=run_id, name="Dashboard", purpose="p", features=["f"], user_actions=[]
    )

    text, is_error = await call(
        "finish_exploration", run_id=run_id, app_summary="A demo shop.", login_status="succeeded"
    )
    assert not is_error and "senior QA analyst" in text and "### P2: Dashboard" in text

    # --- scenarios, and the human gate
    scenarios = [{**SCENARIO, "title": f"Scenario {n}", "feature": "Shop"} for n in (1, 2, 3)]
    text, is_error = await call("save_scenarios", run_id=run_id, scenarios=scenarios)
    assert not is_error and "Decisions are the user's alone" in text

    text, is_error = await call("begin_script_generation", run_id=run_id)
    assert is_error and "Approve or reject every scenario" in text

    for scenario_id in ("TS-001", "TS-002", "TS-003"):
        await call("decide_scenario", run_id=run_id, scenario_id=scenario_id, decision="approved")

    # --- scripts: invalid submissions are refused with reasons, valid ones are written
    text, is_error = await call("begin_script_generation", run_id=run_id)
    assert not is_error and "class BasePage" in text and '"id": "TS-003"' in text

    files = [{"path": "tests/shop/login/test_shop.py", "content": TEST_MODULE_SOURCE}]
    text, is_error = await call("save_test_files", run_id=run_id, files=files)
    assert is_error and "pages/shop/login_page.py with a LoginPage class is required" in text

    files.append({"path": "pages/shop/login_page.py", "content": LOGIN_PAGE_SOURCE})
    text, is_error = await call("save_test_files", run_id=run_id, files=files, notes="n")
    assert not is_error and "Call run_tests" in text

    # --- run
    text, is_error = await call("run_tests", run_id=run_id)
    assert not is_error, text
    assert "2 passed, 1 failed" in text
    assert "[failed] TS-003 Scenario 3" in text

    # The web UI shows the same run, and the password was never stored.
    run = httpx.get(f"http://127.0.0.1:{call.port}/api/runs/{run_id}").json()  # type: ignore[attr-defined]
    assert run["status"] == "executed" and run["driver"] == "assistant"
    assert [page["name"] for page in run["crawl"]["pages"]] == ["Sign in", "Dashboard"]
    assert DEMO_PASSWORD not in httpx.get(f"http://127.0.0.1:{call.port}/api/runs/{run_id}").text  # type: ignore[attr-defined]
