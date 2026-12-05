"""Page object for the order overview step."""

from __future__ import annotations

from playwright.sync_api import Locator

from pages.base_page import BasePage


class CheckoutOverviewPage(BasePage):
    """Checkout: Overview. The last review of the order before it is placed."""

    path = "/checkout-step-two.html"

    @property
    def item_names(self) -> Locator:
        return self.page.locator('[data-test$="-title-link"]')

    @property
    def finish_button(self) -> Locator:
        return self.page.locator('[data-test="finish"]')

    @property
    def cancel_button(self) -> Locator:
        return self.page.locator('[data-test="cancel"]')

    def summary_line(self, text: str) -> Locator:
        """A line of the price summary, matched by its exact text."""
        return self.page.get_by_text(text, exact=True)

    def finish(self) -> None:
        self.finish_button.click()

    def cancel(self) -> None:
        self.cancel_button.click()
