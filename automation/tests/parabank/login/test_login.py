"""Signing in to and out of ParaBank."""

from __future__ import annotations

import pytest
from playwright.sync_api import Page, expect

from config.settings import Settings
from data import load_data
from pages.parabank.accounts_overview_page import AccountsOverviewPage
from pages.parabank.login_page import LoginPage

LOGIN = load_data("parabank/login")


@pytest.mark.scenario("TS-001")
def test_valid_credentials_open_accounts_overview(anonymous_page: Page, settings: Settings) -> None:
    """Valid credentials lead to the accounts overview with a greeting and the services menu."""
    login_page = LoginPage(anonymous_page)
    login_page.open()

    login_page.login(settings.username, settings.password)

    overview = AccountsOverviewPage(anonymous_page)
    expect(overview.heading(LOGIN["overview_heading"])).to_be_visible()
    expect(overview.welcome_message(LOGIN["welcome_pattern"])).to_be_visible()
    for name in LOGIN["account_services"]:
        expect(overview.service_link(name)).to_be_visible()


@pytest.mark.scenario("TS-002")
def test_wrong_password_is_rejected(anonymous_page: Page, settings: Settings) -> None:
    """A wrong password shows an error and leaves the customer signed out."""
    login_page = LoginPage(anonymous_page)
    login_page.open()

    login_page.submit(settings.username, LOGIN["wrong_password"])

    expect(login_page.heading(LOGIN["error_heading"])).to_be_visible()
    expect(login_page.username_input).to_be_visible()
    expect(login_page.heading(LOGIN["overview_heading"])).to_be_hidden()


@pytest.mark.scenario("TS-003")
def test_empty_credentials_are_rejected(anonymous_page: Page) -> None:
    """Submitting the empty login form shows an error and does not sign in."""
    login_page = LoginPage(anonymous_page)
    login_page.open()

    login_page.login_button.click()

    expect(login_page.heading(LOGIN["error_heading"])).to_be_visible()
    expect(login_page.username_input).to_be_visible()
    expect(login_page.heading(LOGIN["overview_heading"])).to_be_hidden()


@pytest.mark.scenario("TS-004")
def test_log_out_ends_the_session(anonymous_page: Page, settings: Settings) -> None:
    """After Log Out the login form is back and the overview needs a new sign-in.

    Signs in within its own browser context, so the session the other tests share stays valid.
    """
    login_page = LoginPage(anonymous_page)
    login_page.open()
    login_page.login(settings.username, settings.password)
    overview = AccountsOverviewPage(anonymous_page)

    overview.log_out()

    expect(login_page.heading(LOGIN["login_heading"])).to_be_visible()
    expect(login_page.username_input).to_be_visible()
    overview.open()
    expect(overview.heading(LOGIN["overview_heading"])).to_be_hidden()
    expect(overview.service_link("Log Out")).to_be_hidden()
