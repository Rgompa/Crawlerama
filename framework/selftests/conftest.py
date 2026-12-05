"""Shared fixtures: a demo site served locally, sample data, and hand-written 'generated' files."""

from __future__ import annotations

import threading
from collections.abc import Iterator
from functools import partial
from http.server import SimpleHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path

import pytest

from crawlerama.config import Settings
from crawlerama.models import CrawlResult, PageRecord, PageSnapshot, Scenario

SITE_DIR = Path(__file__).parent / "fixtures" / "site"
DEMO_USERNAME = "demo"
DEMO_PASSWORD = "s3cret!"

LOGIN_PAGE_SOURCE = '''\
"""Page object for the sign-in page."""

from __future__ import annotations

from playwright.sync_api import Locator

from pages.base_page import BasePage


class LoginPage(BasePage):
    """The sign-in form."""

    path = "/index.html"

    @property
    def error_message(self) -> Locator:
        return self.page.get_by_role("alert")

    def submit(self, username: str, password: str) -> None:
        self.page.get_by_label("Username").fill(username)
        self.page.get_by_label("Password").fill(password)
        self.page.locator('[data-test="login-button"]').click()

    def login(self, username: str, password: str) -> None:
        self.submit(username, password)
        self.page.wait_for_url("**/dashboard.html")
'''

TEST_MODULE_SOURCE = '''\
"""Tests for signing in and the dashboard."""

from __future__ import annotations

import pytest
from playwright.sync_api import Page, expect

from pages.shop.login_page import LoginPage


@pytest.mark.scenario("TS-001")
def test_dashboard_greets_signed_in_user(page: Page) -> None:
    """The signed-in page fixture lands on the dashboard."""
    page.goto("/dashboard.html")
    expect(page.get_by_role("heading", name="Dashboard")).to_be_visible()
    expect(page.get_by_text("Welcome back, demo.")).to_be_visible()


@pytest.mark.scenario("TS-002")
def test_login_rejects_wrong_password(anonymous_page: Page) -> None:
    """A wrong password shows an error."""
    login_page = LoginPage(anonymous_page)
    login_page.open()
    login_page.submit("demo", "wrong")
    expect(login_page.error_message).to_be_visible()


@pytest.mark.scenario("TS-003")
def test_deliberate_failure(page: Page) -> None:
    """Fails on purpose so failure reporting is exercised."""
    page.goto("/dashboard.html")
    expect(page.get_by_role("heading", name="No such heading")).to_be_visible(timeout=500)
'''


class _QuietHandler(SimpleHTTPRequestHandler):
    def log_message(self, *args: object) -> None:
        pass


@pytest.fixture(scope="session")
def demo_site() -> Iterator[str]:
    server = ThreadingHTTPServer(("127.0.0.1", 0), partial(_QuietHandler, directory=str(SITE_DIR)))
    thread = threading.Thread(target=server.serve_forever, daemon=True)
    thread.start()
    yield f"http://127.0.0.1:{server.server_port}"
    server.shutdown()


@pytest.fixture
def settings(tmp_path: Path) -> Settings:
    return Settings(
        _env_file=None,
        workspace_dir=tmp_path / "workspace",
        suite_dir=tmp_path / "suite",  # never the real automation folder
        driver="api",
    )


@pytest.fixture
def sample_crawl() -> CrawlResult:
    snapshot = PageSnapshot(url="https://app.test/login", title="Sign in")
    return CrawlResult(
        app_summary="A demo shop.",
        login_status="succeeded",
        pages=[
            PageRecord(
                id="P1",
                name="Sign in",
                url=snapshot.url,
                purpose="Lets users sign in.",
                features=["Sign in"],
                user_actions=["Submit credentials"],
                snapshot=snapshot,
            )
        ],
    )


@pytest.fixture
def sample_scenarios() -> list[Scenario]:
    return [
        Scenario(id="TS-001", title="Valid login", feature="Login", steps=["Sign in"]),
        Scenario(id="TS-002", title="Invalid login", feature="Login", type="negative"),
    ]
