"""AI-guided exploration: the model drives the browser through tools and documents what it finds."""

from __future__ import annotations

from collections.abc import Callable
from typing import Any

from crawlerama.ai import AIClient
from crawlerama.ai.prompts import (
    EXPLORER_SYSTEM,
    PASSWORD_PLACEHOLDER,
    USERNAME_PLACEHOLDER,
    explorer_kickoff,
)
from crawlerama.config import Settings
from crawlerama.crawler.browser import BrowserActionError, BrowserSession, normalize_url
from crawlerama.crawler.formatting import render_snapshot
from crawlerama.models import ActionRecord, CrawlResult, Credentials, PageRecord

Emit = Callable[[str], None]


class CrawlError(RuntimeError):
    """Exploration could not produce a usable result."""


def _tool(name: str, description: str, properties: dict[str, Any]) -> dict[str, Any]:
    return {
        "name": name,
        "description": description,
        "strict": True,
        "input_schema": {
            "type": "object",
            "properties": properties,
            "required": list(properties),
            "additionalProperties": False,
        },
    }


_REF = {"type": "string", "description": "Element reference from the latest snapshot, e.g. e7."}
_STRING_LIST = {"type": "array", "items": {"type": "string"}}

TOOLS = [
    _tool(
        "navigate",
        "Open a URL inside the application. URLs on other sites are refused.",
        {"url": {"type": "string", "description": "Absolute URL."}},
    ),
    _tool("click", "Click an element.", {"ref": _REF}),
    _tool(
        "type_text",
        "Replace the content of a text field. Use the credential placeholders to sign in.",
        {
            "ref": _REF,
            "text": {"type": "string"},
            "press_enter": {"type": "boolean", "description": "Press Enter after typing."},
        },
    ),
    _tool(
        "select_option",
        "Choose an option in a <select> element by its visible label.",
        {"ref": _REF, "option": {"type": "string"}},
    ),
    _tool("go_back", "Go back one step in the browser history.", {}),
    _tool(
        "record_page",
        "Document the page or view currently shown. Counts against the page budget.",
        {
            "name": {"type": "string", "description": "Short name, e.g. 'Order history'."},
            "purpose": {"type": "string", "description": "What this page is for, in a sentence."},
            "features": {**_STRING_LIST, "description": "Capabilities this page offers."},
            "user_actions": {**_STRING_LIST, "description": "Things a user can do here."},
        },
    ),
    _tool(
        "finish_exploration",
        "End the exploration.",
        {
            "app_summary": {
                "type": "string",
                "description": "What the application is, who uses it, and its functional areas. "
                "If sign-in failed, explain what blocked it.",
            },
            "login_status": {"type": "string", "enum": ["not_required", "succeeded", "failed"]},
        },
    ),
]

BROWSER_TOOLS = {"navigate", "click", "type_text", "select_option", "go_back"}


class Explorer:
    """Runs an exploration on its own, asking the Claude API for each decision."""

    def __init__(self, ai: AIClient, settings: Settings) -> None:
        self._ai = ai
        self._settings = settings

    async def explore(
        self,
        *,
        url: str,
        credentials: Credentials | None,
        max_pages: int,
        show_browser: bool,
        emit: Emit,
    ) -> CrawlResult:
        session = ExplorationSession(
            url,
            credentials=credentials,
            max_pages=max_pages,
            show_browser=show_browser,
            timeout_ms=self._settings.navigation_timeout_ms,
            emit=emit,
        )
        try:
            snapshot = await session.start()
            await self._converse(session, snapshot, emit)
            return session.outcome()
        finally:
            await session.close()

    async def _converse(self, session: ExplorationSession, snapshot: str, emit: Emit) -> None:
        messages: list[dict[str, Any]] = [
            {
                "role": "user",
                "content": explorer_kickoff(
                    start_url=session.start_url,
                    has_credentials=session.has_credentials,
                    max_pages=session.max_pages,
                    snapshot=snapshot,
                ),
            }
        ]
        # A generous ceiling so a confused exploration ends instead of running forever.
        for _ in range(session.max_pages * 8 + 20):
            message = await self._ai.converse(
                system=EXPLORER_SYSTEM,
                messages=messages,
                tools=TOOLS,
                effort=self._settings.crawl_effort,
            )
            # The full content goes back unchanged: it carries the model's reasoning state.
            messages.append({"role": "assistant", "content": message.content})
            calls = [block for block in message.content if block.type == "tool_use"]
            if not calls:
                if session.result.pages and not session.result.app_summary:
                    session.result.app_summary = _text_of(message)
                return
            messages.append({"role": "user", "content": await self._run_calls(session, calls)})
            if session.finished:
                return
        emit("Exploration reached its step limit; continuing with what was recorded.")

    @staticmethod
    async def _run_calls(session: ExplorationSession, calls: list[Any]) -> list[dict[str, Any]]:
        """Execute one turn's tool calls in order and build the matching tool_result blocks."""
        results: list[dict[str, Any]] = []
        browser_used = False
        for call in calls:
            browser_used = browser_used or call.name in BROWSER_TOOLS
            try:
                text, is_error = await session.call(call.name, call.input), False
            except BrowserActionError as error:
                text, is_error = str(error), True
            results.append(
                {
                    "type": "tool_result",
                    "tool_use_id": call.id,
                    "content": [{"type": "text", "text": text}],
                    "is_error": is_error,
                }
            )
        if browser_used and not session.finished:
            # One fresh snapshot per turn, attached to the last result, shows the page as it is now.
            results[-1]["content"].append(
                {"type": "text", "text": "Current snapshot:\n" + await session.snapshot_text()}
            )
        return results


class ExplorationSession:
    """One exploration in progress: the browser, what has been recorded, and the tool handlers.

    Whoever makes the decisions (the Claude API loop above, or a chat assistant through the
    MCP server) drives it through ``call``.
    """

    def __init__(
        self,
        start_url: str,
        *,
        credentials: Credentials | None,
        max_pages: int,
        show_browser: bool,
        timeout_ms: int,
        emit: Emit,
    ) -> None:
        self.start_url = start_url
        self.max_pages = max_pages
        self.result = CrawlResult()
        self.finished = False
        self._browser = BrowserSession(start_url, headless=not show_browser, timeout_ms=timeout_ms)
        self._credentials = credentials
        self._emit = emit

    @property
    def has_credentials(self) -> bool:
        return self._credentials is not None

    async def start(self) -> str:
        """Open the start URL and return the first snapshot as text."""
        try:
            await self._browser.start()
            await self._browser.open_start()
        except BrowserActionError as error:
            await self.close()
            raise CrawlError(str(error)) from error
        self._emit(f"Opened {self._browser.url}")
        return await self.snapshot_text()

    async def close(self) -> None:
        await self._browser.close()

    async def snapshot_text(self) -> str:
        return render_snapshot(await self._browser.snapshot())

    def outcome(self) -> CrawlResult:
        """The finished result, or a CrawlError explaining why there is nothing usable."""
        if self.result.login_status == "failed" and self._credentials is not None:
            raise CrawlError(f"Sign-in did not succeed. {self.result.app_summary}".strip())
        if not self.result.pages:
            detail = self.result.app_summary or "The explorer stopped without documenting a page."
            raise CrawlError(f"Nothing could be documented. {detail}")
        return self.result

    async def call(self, name: str, args: dict[str, Any]) -> str:
        """Carry out one tool call. Raises BrowserActionError with a message for the caller."""
        if self.finished:
            raise BrowserActionError("This exploration has already finished.")
        return await self._dispatch(name, args)

    async def _dispatch(self, name: str, args: dict[str, Any]) -> str:
        browser = self._browser
        if name == "record_page":
            return self._record_page(args)
        if name == "finish_exploration":
            return self._finish(args)

        url_before = browser.url
        element = browser.element(args["ref"]) if "ref" in args else None
        if name == "navigate":
            status, detail = await browser.navigate(args["url"]), args["url"]
        elif name == "click":
            status, detail = await browser.click(args["ref"]), ""
        elif name == "type_text":
            text = self._resolve_placeholders(args["text"], element.type if element else "")
            status = await browser.type_text(args["ref"], text, press_enter=args["press_enter"])
            # Log what the model typed (placeholders intact), never the substituted secret.
            detail = args["text"] + (" + Enter" if args["press_enter"] else "")
        elif name == "select_option":
            status = await browser.select_option(args["ref"], args["option"])
            detail = args["option"]
        elif name == "go_back":
            status, detail = await browser.go_back(), ""
        else:
            raise BrowserActionError(f"Unknown tool {name}.")

        self.result.actions.append(
            ActionRecord(
                step=len(self.result.actions) + 1,
                action=name,
                detail=detail,
                url_before=url_before,
                url_after=browser.url,
                element=element,
            )
        )
        if browser.url != url_before:
            self._emit(f"Moved to {browser.url}")
        return status

    def _resolve_placeholders(self, text: str, field_type: str) -> str:
        uses_username = USERNAME_PLACEHOLDER in text
        uses_password = PASSWORD_PLACEHOLDER in text
        if not (uses_username or uses_password):
            return text
        if self._credentials is None:
            raise BrowserActionError("No credentials were provided for this exploration.")
        # Credentials only go into the application itself (or the sign-in page it redirected
        # to), and the password only into a masked field, so page content cannot trick the
        # explorer into revealing it somewhere readable.
        if not self._browser.is_trusted(self._browser.url):
            raise BrowserActionError("Credentials can only be typed inside the application.")
        if uses_password and field_type != "password":
            raise BrowserActionError("The password placeholder only works in a password field.")
        self._emit("Entered " + ("the password" if uses_password else "the username"))
        return text.replace(USERNAME_PLACEHOLDER, self._credentials.username).replace(
            PASSWORD_PLACEHOLDER, self._credentials.password
        )

    def _record_page(self, args: dict[str, Any]) -> str:
        pages = self.result.pages
        snapshot = self._browser.last_snapshot
        if snapshot is None or not self._browser.is_trusted(snapshot.url):
            raise BrowserActionError("There is no application page to record right now.")
        if len(pages) >= self.max_pages:
            raise BrowserActionError("The page budget is used up. Call finish_exploration now.")
        key = (normalize_url(snapshot.url), args["name"].strip().lower())
        if any((normalize_url(p.url), p.name.strip().lower()) == key for p in pages):
            raise BrowserActionError("This page is already recorded under that name.")
        pages.append(
            PageRecord(
                id=f"P{len(pages) + 1}",
                name=args["name"].strip(),
                url=snapshot.url,
                title=snapshot.title,
                purpose=args["purpose"],
                features=args["features"],
                user_actions=args["user_actions"],
                snapshot=snapshot,
            )
        )
        self._emit(f"Documented page {len(pages)}/{self.max_pages}: {pages[-1].name}")
        remaining = self.max_pages - len(pages)
        if remaining == 0:
            return "Recorded. The page budget is now used up; call finish_exploration."
        return f"Recorded as {pages[-1].id}. {remaining} more page(s) can be recorded."

    def _finish(self, args: dict[str, Any]) -> str:
        self.result.app_summary = args["app_summary"]
        self.result.login_status = args["login_status"]
        self.finished = True
        return "Exploration finished."


def _text_of(message: Any) -> str:
    return "\n".join(block.text for block in message.content if block.type == "text").strip()
