"""Shared fixtures and hooks.

Fixtures available to tests:

* ``page``            a fresh page per test; already signed in when the suite has a LoginPage
* ``anonymous_page``  a fresh page per test that is never signed in
* ``settings``        base URL, credentials and timeouts (see config/settings.py)
"""

from __future__ import annotations

from collections.abc import Iterator
from pathlib import Path
from typing import Any

import pytest
from playwright.sync_api import Browser, Page, expect

from config.settings import PROJECT_ROOT, Settings, load_settings

VIEWPORT = {"width": 1440, "height": 900}


def pytest_configure(config: pytest.Config) -> None:
    expect.set_options(timeout=load_settings().timeout_ms)


def pytest_collection_modifyitems(items: list[pytest.Item]) -> None:
    """Publish each test's scenario id in the JUnit report so results map back to scenarios."""
    for item in items:
        marker = item.get_closest_marker("scenario")
        if marker and marker.args:
            item.user_properties.append(("scenario_id", str(marker.args[0])))


@pytest.fixture(scope="session")
def settings() -> Settings:
    return load_settings()


@pytest.fixture(scope="session")
def base_url(settings: Settings) -> str:
    """Lets tests and page objects navigate with relative paths."""
    return settings.base_url


@pytest.fixture(scope="session")
def auth_state(
    browser: Browser, settings: Settings, tmp_path_factory: pytest.TempPathFactory
) -> Path | None:
    """Sign in once per session and save the browser storage for every test to reuse."""
    if not (PROJECT_ROOT / "pages" / "login_page.py").is_file():
        return None  # this application needs no sign-in
    if not settings.has_credentials:
        pytest.fail("Set APP_USERNAME and APP_PASSWORD (environment or .env) to run this suite.")

    from pages.login_page import LoginPage

    context = browser.new_context(base_url=settings.base_url, viewport=VIEWPORT)
    try:
        login_page = LoginPage(context.new_page())
        login_page.open()
        login_page.login(settings.username, settings.password)
        state_file = tmp_path_factory.mktemp("auth") / "state.json"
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
