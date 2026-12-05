"""Fixtures for this project's tests. The project is named by this folder.

* ``page``            a fresh page per test; already signed in when the project has a LoginPage
* ``anonymous_page``  a fresh page per test that is never signed in
* ``settings``        this project's base URL, credentials and timeouts (config/settings.py)

Every test also gets a screenshot after each page navigation and each click. They are saved
in reports/<project>/screenshots/<test name>/, numbered in the order they were taken, and
embedded in the HTML report.
"""

from __future__ import annotations

import base64
import contextlib
import importlib
import re
import shutil
from collections.abc import Iterator
from pathlib import Path
from typing import Any

import pytest
from playwright.sync_api import Browser, Locator, Page, expect
from playwright.sync_api import Error as PlaywrightError

from config.settings import AUTOMATION_ROOT, Settings, load_settings

PROJECT = Path(__file__).resolve().parent.name
VIEWPORT = {"width": 1440, "height": 900}
SCREENSHOT_DIR = AUTOMATION_ROOT / "reports" / PROJECT / "screenshots"
# How long to let a page settle before it is photographed.
SETTLE_TIMEOUT_MS = 3_000
_SCREENSHOTS = pytest.StashKey[list[Path]]()


@pytest.fixture(scope="session")
def settings() -> Settings:
    return load_settings(PROJECT)


@pytest.fixture(scope="session")
def base_url(settings: Settings) -> str:
    """Lets tests and page objects navigate with relative paths."""
    return settings.base_url


@pytest.fixture(autouse=True)
def _assertion_timeout(settings: Settings) -> None:
    expect.set_options(timeout=settings.timeout_ms)


@pytest.fixture(scope="session")
def auth_state(
    browser: Browser, settings: Settings, tmp_path_factory: pytest.TempPathFactory
) -> Path | None:
    """Sign in once per session and save the browser storage for every test to reuse."""
    if not (AUTOMATION_ROOT / "pages" / PROJECT / "login_page.py").is_file():
        return None  # this application needs no sign-in
    if not settings.has_credentials:
        pytest.fail(
            f"Set {PROJECT.upper()}_USERNAME and {PROJECT.upper()}_PASSWORD "
            "(or APP_USERNAME and APP_PASSWORD) in the environment or .env to run these tests."
        )

    login_page_class = importlib.import_module(f"pages.{PROJECT}.login_page").LoginPage
    context = browser.new_context(base_url=settings.base_url, viewport=VIEWPORT)
    try:
        login_page = login_page_class(context.new_page())
        login_page.open()
        login_page.login(settings.username, settings.password)
        state_file = tmp_path_factory.mktemp(f"auth_{PROJECT}") / "state.json"
        context.storage_state(path=state_file)
    finally:
        context.close()
    return state_file


@pytest.fixture(scope="session")
def browser_context_args(
    browser_context_args: dict[str, Any], settings: Settings, auth_state: Path | None
) -> dict[str, Any]:
    args = {**browser_context_args, "base_url": settings.base_url, "viewport": VIEWPORT}
    if auth_state is not None:
        args["storage_state"] = str(auth_state)
    return args


@pytest.fixture
def anonymous_page(browser: Browser, settings: Settings) -> Iterator[Page]:
    """A page in a clean, signed-out browser context."""
    context = browser.new_context(base_url=settings.base_url, viewport=VIEWPORT)
    yield context.new_page()
    context.close()


def _slug(text: str, limit: int = 60) -> str:
    return re.sub(r"[^A-Za-z0-9]+", "_", text).strip("_").lower()[:limit] or "step"


def _describe(locator: Locator) -> str:
    """A short name for what was clicked, taken from the locator's accessible name or selector."""
    text = str(locator)
    name = re.search(r'name="([^"]+)"', text)
    selector = re.search(r"selector='(.*)'>", text)
    return _slug(name.group(1) if name else selector.group(1) if selector else text)


@pytest.fixture(autouse=True)
def _screenshot_every_step(request: pytest.FixtureRequest, monkeypatch: pytest.MonkeyPatch) -> None:
    """Save a full-page screenshot after every navigation and every click of a test."""
    folder = SCREENSHOT_DIR / _slug(request.node.name, limit=120)
    shutil.rmtree(folder, ignore_errors=True)
    taken = request.node.stash.setdefault(_SCREENSHOTS, [])

    def capture(page: Page, label: str) -> None:
        # A screenshot must never fail a test, for instance when a click closed the page.
        with contextlib.suppress(PlaywrightError):
            page.wait_for_load_state("networkidle", timeout=SETTLE_TIMEOUT_MS)
        path = folder / f"{len(taken) + 1:02d}_{label}.png"
        with contextlib.suppress(PlaywrightError):
            page.screenshot(path=path, full_page=True)
            taken.append(path)

    original_goto, original_click = Page.goto, Locator.click

    def goto(page: Page, url: str, **options: Any) -> Any:
        response = original_goto(page, url, **options)
        capture(page, f"open_{_slug(url.rsplit('/', 1)[-1])}")
        return response

    def click(locator: Locator, **options: Any) -> None:
        label = f"click_{_describe(locator)}"
        original_click(locator, **options)
        capture(locator.page, label)

    monkeypatch.setattr(Page, "goto", goto)
    monkeypatch.setattr(Locator, "click", click)


@pytest.hookimpl(hookwrapper=True)
def pytest_runtest_makereport(item: pytest.Item) -> Iterator[None]:
    """Embed the test's screenshots in the HTML report, in the order they were taken."""
    outcome = yield
    report = outcome.get_result()
    if report.when != "call":
        return
    try:
        from pytest_html import extras
    except ImportError:  # the HTML report plugin is optional
        return
    images = [
        extras.png(base64.b64encode(path.read_bytes()).decode("ascii"), name=path.stem)
        for path in item.stash.get(_SCREENSHOTS, [])
        if path.is_file()
    ]
    report.extras = [*getattr(report, "extras", []), *images]
