"""Login scenarios."""

from __future__ import annotations

import re

import pytest
from playwright.sync_api import Page, expect

from config.settings import Settings
from data import load_data
from pages.saucedemo.inventory_page import InventoryPage
from pages.saucedemo.login_page import LoginPage

USERS = load_data("saucedemo/users")
PRODUCTS = load_data("saucedemo/products")
LOGIN_URL = re.compile(r"saucedemo\.com/?$")


@pytest.mark.scenario("TS-001")
def test_valid_user_can_sign_in(anonymous_page: Page, settings: Settings) -> None:
    """A valid user lands on the product list after signing in."""
    login_page = LoginPage(anonymous_page)
    login_page.open()

    login_page.login(settings.username, settings.password)

    inventory_page = InventoryPage(anonymous_page)
    expect(anonymous_page).to_have_url(re.compile(r"/inventory\.html$"))
    expect(inventory_page.product_names).to_have_count(PRODUCTS["count"])
    expect(inventory_page.cart_link).to_be_visible()


@pytest.mark.scenario("TS-002")
def test_sign_in_rejected_with_wrong_password(anonymous_page: Page, settings: Settings) -> None:
    """A wrong password keeps the user on the login page with an error."""
    login_page = LoginPage(anonymous_page)
    login_page.open()

    login_page.submit(settings.username, USERS["wrong_password"])

    expect(login_page.error_message).to_be_visible()
    expect(anonymous_page).to_have_url(LOGIN_URL)
    expect(login_page.login_button).to_be_visible()


@pytest.mark.scenario("TS-003")
def test_sign_in_requires_username_and_password(anonymous_page: Page) -> None:
    """Submitting the empty form keeps the user on the login page with an error."""
    login_page = LoginPage(anonymous_page)
    login_page.open()

    login_page.login_button.click()

    expect(login_page.error_message).to_be_visible()
    expect(anonymous_page).to_have_url(LOGIN_URL)


@pytest.mark.scenario("TS-004")
def test_locked_out_user_cannot_sign_in(anonymous_page: Page, settings: Settings) -> None:
    """The locked-out demo account is refused."""
    login_page = LoginPage(anonymous_page)
    login_page.open()

    # The login page states that every demo account shares one password.
    login_page.submit(USERS["locked_out_username"], settings.password)

    expect(login_page.error_message).to_be_visible()
    expect(anonymous_page).to_have_url(LOGIN_URL)
