"""MCP server: lets a chat assistant (Claude Code, GitHub Copilot Chat, ...) drive Crawlerama.

It is a thin bridge. The Crawlerama web application owns the browser, the credentials and
all run state; every tool here forwards to it over local HTTP, starting it first if needed.
With this server connected, no Claude API key is required: the chat assistant's own model
does the exploring, the scenario writing and the script writing.

Run with ``crawlerama-mcp`` or ``python -m crawlerama.mcp_server`` (stdio transport).
"""

from __future__ import annotations

import asyncio
import subprocess
import sys
from typing import Any, Literal

import httpx
from mcp.server.mcpserver import MCPServer
from mcp.server.mcpserver.exceptions import ToolError
from typing_extensions import TypedDict

from crawlerama.config import get_settings

_INSTRUCTIONS = """\
Crawlerama explores a web application in a real browser, turns what it finds into reviewed \
test scenarios, and then into a pytest + Playwright suite. You do the thinking; these tools \
do the browsing, storing and running.

The flow, in order:
1. start_exploration (or get_run for a run the user started in the web UI), then browse with \
navigate / click / type_text / select_option / go_back, documenting pages with record_page, \
and end with finish_exploration.
2. Write the scenarios and submit them with save_scenarios.
3. Stop and let the user review. Approving and rejecting scenarios is the user's decision; \
never decide for them.
4. Once every scenario has a decision: begin_script_generation, then save_test_files.
5. run_tests, and report the results.

Every tool result says what state the run is in and what to do next; follow it. If you are \
unsure where a run stands, call get_run. Never ask the user for the application's password \
in chat: it is entered in the Crawlerama web UI or kept in the project's .env file.
"""

server = MCPServer("crawlerama", instructions=_INSTRUCTIONS, log_level="WARNING")

_START_TIMEOUT_SECONDS = 20
_app_process: subprocess.Popen[bytes] | None = None


class ScenarioInput(TypedDict):
    title: str
    feature: str
    type: Literal["positive", "negative", "edge"]
    priority: Literal["high", "medium", "low"]
    preconditions: list[str]
    steps: list[str]
    expected_result: str
    pages: list[str]


class FileInput(TypedDict):
    path: str
    content: str


def _base_url() -> str:
    settings = get_settings()
    return f"http://{settings.host}:{settings.port}"


async def _ensure_app_running(client: httpx.AsyncClient) -> None:
    """Start the Crawlerama web application if nothing answers on its port."""
    global _app_process
    try:
        await client.get("/api/config", timeout=2)
        return
    except httpx.TransportError:
        pass
    log_path = get_settings().workspace_dir / "crawlerama.log"
    log_path.parent.mkdir(parents=True, exist_ok=True)
    with log_path.open("ab") as log:
        # Its own session, so it keeps serving the web UI after this chat session ends.
        _app_process = subprocess.Popen(
            [sys.executable, "-m", "crawlerama"],
            stdin=subprocess.DEVNULL,
            stdout=log,
            stderr=log,
            start_new_session=True,
        )
    for _ in range(_START_TIMEOUT_SECONDS * 4):
        await asyncio.sleep(0.25)
        try:
            await client.get("/api/config", timeout=2)
            return
        except httpx.TransportError:
            continue
    raise ToolError(f"Crawlerama did not start. See {log_path} for the reason.")


async def _call(tool: str, **args: Any) -> str:
    async with httpx.AsyncClient(base_url=_base_url(), timeout=180) as client:
        await _ensure_app_running(client)
        response = await client.post(f"/api/assistant/{tool}", json=args)
    response.raise_for_status()
    result = response.json()
    if result["is_error"]:
        raise ToolError(result["text"])
    return result["text"]


# ------------------------------------------------------------------ run overview


@server.tool(structured_output=False)
async def start_exploration(
    url: str, max_pages: int = 10, show_browser: bool = False, project: str = ""
) -> str:
    """Open a web application in a browser and begin exploring it.

    Only for applications the user owns or is authorized to test. Sign-in credentials, if
    any, are read from the .env file; never ask for them in chat. Returns the run id, how to
    explore, and the first page snapshot.

    project names the sub-folders the application's automation suite is kept in (lower-case
    letters, digits and underscores). Leave it empty to derive it from the URL, unless the
    user gave a name. Exploring a site again under the same project regenerates that
    project's suite.
    """
    return await _call(
        "start_exploration",
        url=url,
        max_pages=max_pages,
        show_browser=show_browser,
        project=project,
    )


@server.tool(structured_output=False)
async def list_runs() -> str:
    """List all runs with their ids and states."""
    return await _call("list_runs")


@server.tool(structured_output=False)
async def get_run(run_id: str) -> str:
    """Report where a run stands and what to do next. Use it to pick up any run."""
    return await _call("get_run", run_id=run_id)


# -------------------------------------------------------------------- exploring


@server.tool(structured_output=False)
async def navigate(run_id: str, url: str) -> str:
    """Open an absolute URL inside the application. URLs on other sites are refused."""
    return await _call("navigate", run_id=run_id, url=url)


@server.tool(structured_output=False)
async def click(run_id: str, ref: str) -> str:
    """Click an element, by its reference from the latest snapshot (for example e7)."""
    return await _call("click", run_id=run_id, ref=ref)


@server.tool(structured_output=False)
async def type_text(run_id: str, ref: str, text: str, press_enter: bool = False) -> str:
    """Replace the content of a text field.

    To sign in, type the placeholders {{USERNAME}} and {{PASSWORD}}; the real values are
    filled in locally and are never shown to you.
    """
    return await _call("type_text", run_id=run_id, ref=ref, text=text, press_enter=press_enter)


@server.tool(structured_output=False)
async def select_option(run_id: str, ref: str, option: str) -> str:
    """Choose an option in a <select> element by its visible label."""
    return await _call("select_option", run_id=run_id, ref=ref, option=option)


@server.tool(structured_output=False)
async def go_back(run_id: str) -> str:
    """Go back one step in the browser history."""
    return await _call("go_back", run_id=run_id)


@server.tool(structured_output=False)
async def record_page(
    run_id: str, name: str, purpose: str, features: list[str], user_actions: list[str]
) -> str:
    """Document the page or view currently shown. Counts against the page budget."""
    return await _call(
        "record_page",
        run_id=run_id,
        name=name,
        purpose=purpose,
        features=features,
        user_actions=user_actions,
    )


@server.tool(structured_output=False)
async def finish_exploration(
    run_id: str, app_summary: str, login_status: Literal["not_required", "succeeded", "failed"]
) -> str:
    """End the exploration and close the browser. Returns what is needed to write scenarios."""
    return await _call(
        "finish_exploration", run_id=run_id, app_summary=app_summary, login_status=login_status
    )


# -------------------------------------------------------------------- scenarios


@server.tool(structured_output=False)
async def save_scenarios(run_id: str, scenarios: list[ScenarioInput]) -> str:
    """Submit the complete list of high-level test scenarios for the user to review."""
    return await _call("save_scenarios", run_id=run_id, scenarios=scenarios)


@server.tool(structured_output=False)
async def decide_scenario(
    run_id: str, scenario_id: str, decision: Literal["approved", "rejected"]
) -> str:
    """Record the user's decision on one scenario.

    Only call this for a decision the user has explicitly stated in this conversation.
    """
    return await _call("decide_scenario", run_id=run_id, scenario_id=scenario_id, decision=decision)


# ---------------------------------------------------------------------- scripts


@server.tool(structured_output=False)
async def begin_script_generation(run_id: str) -> str:
    """Start writing the automation suite for the approved scenarios.

    Fails until every scenario has a decision. Returns the approved scenarios, the
    exploration data, the existing framework files and the coding standards to follow.
    """
    return await _call("begin_script_generation", run_id=run_id)


@server.tool(structured_output=False)
async def save_test_files(run_id: str, files: list[FileInput], notes: str = "") -> str:
    """Submit all page objects, test modules and test data files at once.

    Paths must be pages/<project>/<name>_page.py, tests/<project>/<feature>/test_<name>.py or
    data/<project>/<name>.json, with the run's project name. If validation finds problems
    nothing is saved and they are listed; fix them and submit the full set again. Use notes
    to tell the reviewer about assumptions.
    """
    return await _call("save_test_files", run_id=run_id, files=files, notes=notes)


@server.tool(structured_output=False)
async def run_tests(run_id: str, headed: bool = False) -> str:
    """Run the generated suite. Returns the results, or says to check back if still running."""
    return await _call("run_tests", run_id=run_id, headed=headed)


@server.tool(structured_output=False)
async def get_test_results(run_id: str) -> str:
    """Fetch the results of the latest test run."""
    return await _call("get_test_results", run_id=run_id)


def main() -> None:
    server.run("stdio")


if __name__ == "__main__":
    main()
