"""Page object for the ParaBank home page with the customer login form."""

from __future__ import annotations

from playwright.sync_api import Locator

from pages.base_page import BasePage


class LoginPage(BasePage):
    """The public home page, which holds the customer login form."""

    path = "/parabank/index.htm"

    @property
    def username_input(self) -> Locator:
        return self.page.locator('input[name="username"]')

    @property
    def password_input(self) -> Locator:
        return self.page.locator('input[name="password"]')

    @property
    def login_button(self) -> Locator:
        return self.page.get_by_role("button", name="Log In")

    def heading(self, name: str) -> Locator:
        """A heading on the page, such as the login panel title or an error title."""
        return self.page.get_by_role("heading", name=name, exact=True)

    def submit(self, username: str, password: str) -> None:
        """Fill in the login form and send it, whatever the outcome."""
        self.username_input.fill(username)
        self.password_input.fill(password)
        self.login_button.click()

    def login(self, username: str, password: str) -> None:
        """Sign in and return once the accounts overview is shown."""
        self.submit(username, password)
        self.page.wait_for_url("**/overview.htm*")
