"""Orchestrates a run through its stages and owns the background work for each stage.

    crawling -> generating_scenarios -> awaiting_review -> generating_scripts
             -> scripts_ready -> executing -> executed

A failure during discovery ends the run (``failed``). A failure while generating scripts or
executing them returns the run to the previous resting state with ``error`` set, so the user
can adjust and try again.

Two drivers can move a run through the thinking stages. With ``api`` the application calls the
Claude API itself in a background task. With ``assistant`` the run waits in each busy state
until a chat assistant, connected through the MCP server, does that stage's work by calling
the ``assisted`` methods below.
"""

from __future__ import annotations

import asyncio
import logging
from collections.abc import Awaitable, Callable, Coroutine
from dataclasses import dataclass
from pathlib import Path
from typing import Any

from crawlerama.ai import AIClient, AIError
from crawlerama.automation.generator import (
    GeneratedSuite,
    GenerationError,
    ScriptGenerator,
    validate_suite,
    write_scaffold,
    write_suite,
)
from crawlerama.automation.runner import run_suite
from crawlerama.config import Settings
from crawlerama.crawler import CrawlError, Explorer
from crawlerama.crawler.browser import origin_of
from crawlerama.crawler.explorer import BROWSER_TOOLS, ExplorationSession
from crawlerama.models import (
    BUSY_STATUSES,
    CrawlResult,
    Credentials,
    ExecutionSummary,
    Run,
    RunEvent,
    RunStatus,
    Scenario,
    ScenarioStatus,
    is_valid_project_name,
)
from crawlerama.scenarios.generator import ScenarioGenerator, ScenarioPlan, to_scenarios
from crawlerama.storage import RunNotFoundError, RunStore, new_run_id

logger = logging.getLogger(__name__)

_MAX_EVENTS = 400
_REVIEWABLE = frozenset({RunStatus.AWAITING_REVIEW, RunStatus.SCRIPTS_READY, RunStatus.EXECUTED})
_RUNNABLE = frozenset({RunStatus.SCRIPTS_READY, RunStatus.EXECUTED})
_EXPECTED_ERRORS = (AIError, CrawlError, GenerationError)


class ConflictError(RuntimeError):
    """The request is valid but the run is not in a state that allows it."""


@dataclass
class Services:
    """The four pieces of real work, injectable so the pipeline can be tested without them."""

    explore: Callable[..., Awaitable[CrawlResult]]
    plan_scenarios: Callable[[CrawlResult], Awaitable[list[Scenario]]]
    generate_scripts: Callable[..., Awaitable[tuple[list[str], str]]]
    run_suite: Callable[..., Awaitable[ExecutionSummary]]


def default_services(settings: Settings) -> Services:
    ai = AIClient(settings)
    return Services(
        explore=Explorer(ai, settings).explore,
        plan_scenarios=ScenarioGenerator(ai, settings).generate,
        generate_scripts=ScriptGenerator(ai, settings).generate,
        run_suite=run_suite,
    )


class RunManager:
    def __init__(self, settings: Settings, store: RunStore, services: Services) -> None:
        self._settings = settings
        self._store = store
        self._services = services
        self._runs: dict[str, Run] = {}
        # Passwords live here only, for the lifetime of the process.
        self._credentials: dict[str, Credentials] = {}
        self._tasks: dict[str, asyncio.Task[None]] = {}
        # Live browsers of assistant-driven explorations.
        self._sessions: dict[str, ExplorationSession] = {}

    # ---------------------------------------------------------------- lifecycle

    def recover(self) -> None:
        """Load saved runs; anything that was mid-stage when the process stopped is unwound."""
        resting_state = {
            RunStatus.CRAWLING: RunStatus.FAILED,
            RunStatus.GENERATING_SCENARIOS: RunStatus.FAILED,
            RunStatus.GENERATING_SCRIPTS: RunStatus.AWAITING_REVIEW,
            RunStatus.EXECUTING: RunStatus.SCRIPTS_READY,
        }
        # An assistant-driven run waiting for scenarios or scripts loses nothing in a restart.
        resumable = {RunStatus.GENERATING_SCENARIOS, RunStatus.GENERATING_SCRIPTS}
        for run in self._store.load_all():
            self._runs[run.id] = run
            if run.driver == "assistant" and run.status in resumable:
                continue
            if run.status in resting_state:
                run.status = resting_state[run.status]
                run.error = "Crawlerama was restarted while this step was in progress."
                self._store.save(run)

    async def shutdown(self) -> None:
        tasks = list(self._tasks.values())
        for task in tasks:
            task.cancel()
        await asyncio.gather(*tasks, return_exceptions=True)
        for session in self._sessions.values():
            await session.close()
        self._sessions.clear()

    # ------------------------------------------------------------------ queries

    def list_runs(self) -> list[Run]:
        return sorted(self._runs.values(), key=lambda run: run.created_at, reverse=True)

    def get(self, run_id: str) -> Run:
        try:
            return self._runs[run_id]
        except KeyError:
            raise RunNotFoundError(run_id) from None

    def needs_credentials(self, run: Run) -> bool:
        return run.uses_login and self._credentials_for(run) is None

    def _credentials_for(self, run: Run) -> Credentials | None:
        if not run.uses_login:
            return None
        return self._credentials.get(run.id) or self._settings.saved_credentials(run.project)

    @property
    def suite_dir(self) -> Path:
        """Root of the generated suites; each project has its own sub-folders below it."""
        return self._settings.suite_dir.resolve()

    # ----------------------------------------------------------------- commands

    async def create(
        self,
        *,
        url: str,
        credentials: Credentials | None,
        max_pages: int,
        show_browser: bool,
        project: str = "",
    ) -> Run:
        """Start a run. ``project`` names the suite's folders; empty derives it from the URL."""
        if project and not is_valid_project_name(project):
            raise ConflictError(
                "A project name starts with a lower-case letter and contains only lower-case "
                "letters, digits and underscores (at most 40 characters)."
            )
        run = Run(
            project=project,
            driver=self._settings.driver,
            id=new_run_id(),
            url=url,
            username=credentials.username if credentials else "",
            uses_login=credentials is not None,
            max_pages=max_pages,
            show_browser=show_browser,
        )
        self._runs[run.id] = run
        if credentials is not None:
            self._credentials[run.id] = credentials
        self._log(run, f"Starting exploration of {url} (up to {max_pages} pages).")
        if run.driver == "api":
            self._start(run, self._discover(run), on_failure=RunStatus.FAILED)
            return run

        session = ExplorationSession(
            url,
            credentials=credentials,
            max_pages=max_pages,
            show_browser=show_browser,
            timeout_ms=self._settings.navigation_timeout_ms,
            emit=lambda message: self._log(run, message),
        )
        try:
            await session.start()
        except CrawlError as error:
            self._fail(run, RunStatus.FAILED, str(error))
            return run
        self._sessions[run.id] = session
        run.crawl = session.result  # the same object, so the UI shows pages as they are recorded
        self._log(run, "The browser is open. Waiting for the chat assistant to explore.")
        return run

    def update_scenario(self, run_id: str, scenario_id: str, changes: dict[str, Any]) -> Run:
        run = self._reviewable(run_id)
        index = next((i for i, s in enumerate(run.scenarios) if s.id == scenario_id), None)
        if index is None:
            raise RunNotFoundError(f"{run_id}/{scenario_id}")
        run.scenarios[index] = run.scenarios[index].model_copy(update=changes)
        self._store.save(run)
        return run

    def decide_pending(self, run_id: str, status: ScenarioStatus) -> Run:
        run = self._reviewable(run_id)
        for scenario in run.scenarios:
            if scenario.status is ScenarioStatus.PENDING:
                scenario.status = status
        self._store.save(run)
        return run

    def generate(self, run_id: str) -> Run:
        run = self._reviewable(run_id)
        if any(s.status is ScenarioStatus.PENDING for s in run.scenarios):
            raise ConflictError("Approve or reject every scenario before generating scripts.")
        if not any(s.status is ScenarioStatus.APPROVED for s in run.scenarios):
            raise ConflictError("Approve at least one scenario to generate scripts.")
        if run.driver == "assistant":
            write_scaffold(self.suite_dir, run.project, origin_of(run.url))
            self._enter(
                run,
                RunStatus.GENERATING_SCRIPTS,
                "Ready for the chat assistant to write the automation scripts.",
            )
            return run
        self._enter(run, RunStatus.GENERATING_SCRIPTS, "Generating automation scripts.")
        self._start(run, self._generate(run), on_failure=RunStatus.AWAITING_REVIEW)
        return run

    def execute(self, run_id: str, *, headed: bool, credentials: Credentials | None) -> Run:
        run = self.get(run_id)
        if run.status not in _RUNNABLE:
            raise ConflictError("There are no generated scripts ready to run.")
        if credentials is not None:
            self._credentials[run.id] = credentials
        if self.needs_credentials(run):
            raise ConflictError(
                "Credentials are needed to run the tests. Enter them in the web UI, or set "
                f"{run.project.upper()}_USERNAME and {run.project.upper()}_PASSWORD in .env "
                "and restart."
            )
        self._enter(run, RunStatus.EXECUTING, "Running the generated tests.")
        self._start(run, self._execute(run, headed), on_failure=RunStatus.SCRIPTS_READY)
        return run

    async def delete(self, run_id: str) -> None:
        run = self.get(run_id)
        task = self._tasks.pop(run.id, None)
        if task is not None:
            task.cancel()
            await asyncio.gather(task, return_exceptions=True)
        session = self._sessions.pop(run.id, None)
        if session is not None:
            await session.close()
        self._runs.pop(run.id, None)
        self._credentials.pop(run.id, None)
        self._store.delete(run.id)

    async def wait_until_idle(self, run_id: str, timeout: float) -> Run:
        """Wait for the run's background work, up to ``timeout`` seconds; return the run."""
        task = self._tasks.get(run_id)
        if task is not None:
            await asyncio.wait({task}, timeout=timeout)
        return self.get(run_id)

    # --------------------------------------------------------- assisted stages

    def session(self, run_id: str) -> ExplorationSession:
        run = self.get(run_id)
        session = self._sessions.get(run.id)
        if session is None or run.status is not RunStatus.CRAWLING:
            raise ConflictError("This run has no exploration in progress.")
        return session

    async def assisted_step(self, run_id: str, tool: str, args: dict[str, Any]) -> str:
        """Carry out one exploration tool call; browser actions also return the new snapshot."""
        session = self.session(run_id)
        status = await session.call(tool, args)
        self._store.save(self.get(run_id))
        if tool in BROWSER_TOOLS:
            return f"{status}\n\nCurrent snapshot:\n{await session.snapshot_text()}"
        return status

    async def assisted_finish(self, run_id: str, args: dict[str, Any]) -> Run:
        session = self.session(run_id)
        run = self.get(run_id)
        await session.call("finish_exploration", args)
        await session.close()
        del self._sessions[run.id]
        try:
            run.crawl = session.outcome()
        except CrawlError as error:
            self._fail(run, RunStatus.FAILED, str(error))
            raise ConflictError(str(error)) from error
        self._enter(
            run,
            RunStatus.GENERATING_SCENARIOS,
            f"Exploration finished: {len(run.crawl.pages)} page(s) documented. "
            "Waiting for the chat assistant to write test scenarios.",
        )
        return run

    def assisted_scenarios(self, run_id: str, plan: ScenarioPlan) -> Run:
        run = self.get(run_id)
        if run.status is not RunStatus.GENERATING_SCENARIOS or run.crawl is None:
            raise ConflictError("This run is not waiting for scenarios.")
        if not plan.scenarios:
            raise ConflictError("Provide at least one scenario.")
        run.scenarios = to_scenarios(plan, run.crawl)
        self._enter(
            run,
            RunStatus.AWAITING_REVIEW,
            f"{len(run.scenarios)} scenario(s) are ready for review.",
        )
        return run

    def approved_scenarios(self, run: Run) -> list[Scenario]:
        return [s for s in run.scenarios if s.status is ScenarioStatus.APPROVED]

    async def assisted_suite(self, run_id: str, suite: GeneratedSuite) -> Run:
        run = self.get(run_id)
        if run.status is not RunStatus.GENERATING_SCRIPTS or run.crawl is None:
            raise ConflictError("This run is not waiting for automation scripts.")
        approved = self.approved_scenarios(run)
        problems = validate_suite(
            suite,
            project=run.project,
            scenario_ids=[scenario.id for scenario in approved],
            login_required=run.crawl.login_status == "succeeded",
        )
        if problems:
            raise GenerationError(
                "Nothing was saved. Fix these problems and submit the complete set again:\n- "
                + "\n- ".join(problems)
            )
        run.generated_files = await write_suite(
            self.suite_dir,
            run.project,
            origin_of(run.url),
            suite,
            lambda message: self._log(run, message),
        )
        run.generation_notes = suite.notes
        run.execution = None
        self._enter(
            run,
            RunStatus.SCRIPTS_READY,
            f"Automation suite generated for {len(approved)} scenario(s).",
        )
        return run

    # ------------------------------------------------------------------- stages

    async def _discover(self, run: Run) -> None:
        run.crawl = await self._services.explore(
            url=run.url,
            credentials=self._credentials_for(run),
            max_pages=run.max_pages,
            show_browser=run.show_browser,
            emit=lambda message: self._log(run, message),
        )
        self._enter(
            run,
            RunStatus.GENERATING_SCENARIOS,
            f"Exploration finished: {len(run.crawl.pages)} page(s) documented. "
            "Writing test scenarios.",
        )
        run.scenarios = await self._services.plan_scenarios(run.crawl)
        self._enter(
            run,
            RunStatus.AWAITING_REVIEW,
            f"{len(run.scenarios)} scenario(s) are ready for review.",
        )

    async def _generate(self, run: Run) -> None:
        assert run.crawl is not None
        approved = self.approved_scenarios(run)
        run.generated_files, run.generation_notes = await self._services.generate_scripts(
            start_url=run.url,
            project=run.project,
            crawl=run.crawl,
            scenarios=approved,
            suite_dir=self.suite_dir,
            emit=lambda message: self._log(run, message),
        )
        run.execution = None
        self._enter(
            run,
            RunStatus.SCRIPTS_READY,
            f"Automation suite generated for {len(approved)} scenario(s).",
        )

    async def _execute(self, run: Run, headed: bool) -> None:
        run.execution = await self._services.run_suite(
            self.suite_dir,
            run.project,
            base_url=origin_of(run.url),
            credentials=self._credentials_for(run),
            headed=headed,
            timeout_seconds=self._settings.test_timeout_seconds,
        )
        summary = run.execution
        self._enter(
            run,
            RunStatus.EXECUTED,
            f"Test run finished: {summary.passed} passed, {summary.failed + summary.errors} "
            f"failed, {summary.skipped} skipped.",
        )

    # ---------------------------------------------------------------- internals

    def _reviewable(self, run_id: str) -> Run:
        run = self.get(run_id)
        if run.driver == "assistant" and run.status is RunStatus.GENERATING_SCRIPTS:
            # Nothing is running yet, so the user may still change their mind.
            run.status = RunStatus.AWAITING_REVIEW
        if run.status not in _REVIEWABLE:
            raise ConflictError("Scenarios cannot be changed while the run is in this state.")
        return run

    def _enter(self, run: Run, status: RunStatus, message: str) -> None:
        run.status = status
        run.error = ""
        self._log(run, message)

    def _fail(self, run: Run, status: RunStatus, message: str) -> None:
        run.status = status
        run.error = message
        self._log(run, message, level="error")

    def _log(self, run: Run, message: str, level: str = "info") -> None:
        run.events.append(RunEvent(message=message, level=level))
        del run.events[:-_MAX_EVENTS]
        self._store.save(run)

    def _start(self, run: Run, work: Coroutine[Any, Any, None], *, on_failure: RunStatus) -> None:
        assert run.status in BUSY_STATUSES
        task = asyncio.create_task(self._guard(run, work, on_failure))
        self._tasks[run.id] = task
        task.add_done_callback(
            lambda done: self._tasks.pop(run.id, None) if self._tasks.get(run.id) is done else None
        )

    async def _guard(
        self, run: Run, work: Coroutine[Any, Any, None], on_failure: RunStatus
    ) -> None:
        try:
            await work
            return
        except _EXPECTED_ERRORS as error:
            message = str(error)
        except Exception as error:  # noqa: BLE001 - a background task must never die silently
            logger.exception("Run %s failed unexpectedly", run.id)
            message = f"Unexpected error: {error}"
        self._fail(run, on_failure, message)
