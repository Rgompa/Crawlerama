"""Page object for the ParaBank accounts overview, shown after signing in."""

from __future__ import annotations

import re

from playwright.sync_api import Locator

from pages.base_page import BasePage


class AccountsOverviewPage(BasePage):
    """Lists the customer's accounts and offers the Account Services menu."""

    path = "/parabank/overview.htm"

    def heading(self, name: str) -> Locator:
        return self.page.get_by_role("heading", name=name, exact=True)

    def welcome_message(self, pattern: str) -> Locator:
        """The greeting that names the signed-in customer."""
        return self.page.get_by_text(re.compile(pattern))

    def service_link(self, name: str) -> Locator:
        """A link of the Account Services menu."""
        return self.page.get_by_role("link", name=name, exact=True)

    @property
    def account_rows(self) -> Locator:
        """Table rows that describe an account: they link to the account's activity."""
        return self.page.get_by_role("row").filter(has=self.page.locator('a[href*="activity.htm"]'))

    def amount_cells(self, row: Locator) -> Locator:
        """The cells of a row that hold amounts of money."""
        return row.get_by_role("cell").filter(has_text="$")

    def total_row(self, label: str) -> Locator:
        return self.page.get_by_role("row").filter(has_text=label)

    def log_out(self) -> None:
        self.service_link("Log Out").click()
