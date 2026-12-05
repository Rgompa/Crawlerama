"""Page object for the login page."""

from __future__ import annotations

from playwright.sync_api import Locator

from pages.base_page import BasePage


class LoginPage(BasePage):
    """The sign-in form shown at the root of the site."""

    path = "/"

    @property
    def username_input(self) -> Locator:
        return self.page.locator('[data-test="username"]')

    @property
    def password_input(self) -> Locator:
        return self.page.locator('[data-test="password"]')

    @property
    def login_button(self) -> Locator:
        return self.page.locator('[data-test="login-button"]')

    @property
    def error_message(self) -> Locator:
        return self.page.locator('[data-test="error"]')

    def submit(self, username: str, password: str) -> None:
        """Fill in the form and click Login, without waiting for the outcome."""
        self.username_input.fill(username)
        self.password_input.fill(password)
        self.login_button.click()

    def login(self, username: str, password: str) -> None:
        """Sign in and wait until the product list is shown."""
        self.submit(username, password)
        self.page.wait_for_url("**/inventory.html")
