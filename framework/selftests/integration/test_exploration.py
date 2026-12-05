"""The real browser against the demo site, with the model's decisions scripted."""

from __future__ import annotations

from types import SimpleNamespace
from typing import Any

import pytest

from crawlerama.config import Settings
from crawlerama.crawler.browser import BrowserActionError, BrowserSession
from crawlerama.crawler.explorer import CrawlError, Explorer
from crawlerama.crawler.formatting import render_snapshot
from crawlerama.models import Credentials
from selftests.conftest import DEMO_PASSWORD, DEMO_USERNAME

pytestmark = pytest.mark.browser


def _ref(snapshot_text: str, marker: str) -> str:
    """Find the reference of the element whose description contains ``marker``."""
    line = next(line for line in snapshot_text.splitlines() if marker in line)
    return line.split("]")[0].lstrip("[")


class _ScriptedModel:
    """Stands in for the model: each step looks at the latest snapshot and returns tool calls."""

    def __init__(self, *steps: Any) -> None:
        self._steps = list(steps)
        self.transcript: list[dict[str, Any]] = []

    async def converse(self, *, messages: list[dict[str, Any]], **_: Any) -> SimpleNamespace:
        self.transcript = messages
        last = messages[-1]["content"]
        text = last if isinstance(last, str) else "\n".join(
            part["text"] for block in last for part in block["content"]
        )  # fmt: skip
        calls = self._steps.pop(0)(text)
        return SimpleNamespace(
            content=[
                SimpleNamespace(type="tool_use", id=f"call{index}", name=name, input=arguments)
                for index, (name, arguments) in enumerate(calls)
            ]
        )


def _type(text: str, marker: str, value: str, *, enter: bool = False) -> tuple[str, dict[str, Any]]:
    return ("type_text", {"ref": _ref(text, marker), "text": value, "press_enter": enter})


def _record(name: str) -> tuple[str, dict[str, Any]]:
    return ("record_page", {"name": name, "purpose": "p", "features": ["f"], "user_actions": []})


async def test_snapshot_describes_visible_elements(demo_site: str) -> None:
    async with BrowserSession(f"{demo_site}/index.html") as browser:
        await browser.open_start()
        snapshot = await browser.snapshot()

    text = render_snapshot(snapshot)
    assert snapshot.title == "Demo Shop - Sign in"
    assert snapshot.headings == ["Sign in"]
    assert 'input[type=password] label="Password" name=password id=pass' in text
    assert 'button[type=submit] text="Sign in" data-test=login-button' in text


async def test_explorer_signs_in_and_documents_pages(demo_site: str, settings: Settings) -> None:
    model = _ScriptedModel(
        lambda text: [
            _record("Sign in"),
            _type(text, "name=username", "{{USERNAME}}"),
            _type(text, "name=password", "{{PASSWORD}}", enter=True),
        ],
        lambda text: [
            _record("Dashboard"),
            ("select_option", {"ref": _ref(text, "Sort by"), "option": "Price"}),
            ("click", {"ref": _ref(text, 'text="Orders"')}),
        ],
        lambda text: [
            _record("Orders"),
            ("finish_exploration", {"app_summary": "A demo shop.", "login_status": "succeeded"}),
        ],
    )
    events: list[str] = []

    crawl = await Explorer(model, settings).explore(  # type: ignore[arg-type]
        url=f"{demo_site}/index.html",
        credentials=Credentials(username=DEMO_USERNAME, password=DEMO_PASSWORD),
        max_pages=5,
        show_browser=False,
        emit=events.append,
    )

    assert [page.name for page in crawl.pages] == ["Sign in", "Dashboard", "Orders"]
    assert crawl.pages[1].url.endswith("/dashboard.html")
    assert "Hidden action" not in [e.text for e in crawl.pages[1].snapshot.elements]
    assert [action.action for action in crawl.actions] == [
        "type_text", "type_text", "select_option", "click",
    ]  # fmt: skip
    assert crawl.login_status == "succeeded"
    # The secret is used in the browser but never appears in what the model or the log sees.
    assert DEMO_PASSWORD not in repr(model.transcript)
    assert DEMO_PASSWORD not in crawl.model_dump_json()
    assert DEMO_PASSWORD not in " ".join(events)


async def test_password_placeholder_is_refused_outside_password_fields(
    demo_site: str, settings: Settings
) -> None:
    model = _ScriptedModel(
        lambda text: [_type(text, "name=username", "{{PASSWORD}}")],
        lambda text: [
            ("finish_exploration", {"app_summary": "Blocked.", "login_status": "failed"})
        ],
    )

    with pytest.raises(CrawlError, match="Sign-in did not succeed"):
        await Explorer(model, settings).explore(  # type: ignore[arg-type]
            url=f"{demo_site}/index.html",
            credentials=Credentials(username=DEMO_USERNAME, password=DEMO_PASSWORD),
            max_pages=5,
            show_browser=False,
            emit=lambda _: None,
        )

    refusal = model.transcript[2]["content"][0]  # the result of the first tool call
    assert refusal["is_error"] is True
    assert "only works in a password field" in refusal["content"][0]["text"]


async def test_browser_stays_inside_the_application(demo_site: str) -> None:
    async with BrowserSession(f"{demo_site}/index.html") as browser:
        await browser.open_start()
        snapshot = await browser.snapshot()

        with pytest.raises(BrowserActionError, match="outside the application"):
            await browser.navigate("https://example.com/")
        with pytest.raises(BrowserActionError, match="No element e999"):
            await browser.click("e999")

        external = next(e for e in snapshot.elements if e.text == "External help")
        await browser.page.route("https://example.com/**", lambda route: route.fulfill(body="x"))
        status = await browser.click(external.ref)

        assert "outside the application" in status
        assert browser.url.startswith(demo_site)
