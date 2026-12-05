"""Fixtures for this project's tests. The project is named by this folder.

* ``page``            a fresh page per test; already signed in when the project has a LoginPage
* ``anonymous_page``  a fresh page per test that is never signed in
* ``settings``        this project's base URL, credentials and timeouts (config/settings.py)
"""

from __future__ import annotations

import importlib
from collections.abc import Iterator
from pathlib import Path
from typing import Any

import pytest
from playwright.sync_api import Browser, Page, expect

from config.settings import AUTOMATION_ROOT, Settings, load_settings

PROJECT = Path(__file__).resolve().parent.name
VIEWPORT = {"width": 1440, "height": 900}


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
