"""Page object for the first checkout step."""

from __future__ import annotations

from playwright.sync_api import Locator

from pages.base_page import BasePage


class CheckoutInformationPage(BasePage):
    """Checkout: Your Information. Collects the buyer's name and postal code."""

    path = "/checkout-step-one.html"

    @property
    def first_name_input(self) -> Locator:
        return self.page.locator('[data-test="firstName"]')

    @property
    def continue_button(self) -> Locator:
        return self.page.locator('[data-test="continue"]')

    @property
    def error_message(self) -> Locator:
        return self.page.locator('[data-test="error"]')

    def fill_details(self, first_name: str, last_name: str, postal_code: str) -> None:
        self.first_name_input.fill(first_name)
        self.page.locator('[data-test="lastName"]').fill(last_name)
        self.page.locator('[data-test="postalCode"]').fill(postal_code)

    def continue_to_overview(self) -> None:
        self.continue_button.click()
