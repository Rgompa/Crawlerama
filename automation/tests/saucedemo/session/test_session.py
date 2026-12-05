"""Session scenarios."""

from __future__ import annotations

import re

import pytest
from playwright.sync_api import Page, expect

from pages.saucedemo.inventory_page import InventoryPage
from pages.saucedemo.login_page import LoginPage


@pytest.mark.scenario("TS-016")
def test_user_can_log_out(page: Page) -> None:
    """Logout in the side menu returns to the login page."""
    inventory_page = InventoryPage(page)
    inventory_page.open()

    inventory_page.logout()

    expect(page).to_have_url(re.compile(r"saucedemo\.com/?$"))
    expect(LoginPage(page).login_button).to_be_visible()
