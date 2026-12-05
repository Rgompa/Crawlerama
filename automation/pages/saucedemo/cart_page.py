"""Page object for the shopping cart."""

from __future__ import annotations

from playwright.sync_api import Locator

from pages.base_page import BasePage


class CartPage(BasePage):
    """The list of products added to the cart."""

    path = "/cart.html"

    @property
    def item_names(self) -> Locator:
        return self.page.locator('[data-test$="-title-link"]')

    @property
    def checkout_button(self) -> Locator:
        return self.page.locator('[data-test="checkout"]')

    @property
    def continue_shopping_button(self) -> Locator:
        return self.page.locator('[data-test="continue-shopping"]')

    def remove(self, product_slug: str) -> None:
        self.page.locator(f'[data-test="remove-{product_slug}"]').click()

    def checkout(self) -> None:
        self.checkout_button.click()

    def continue_shopping(self) -> None:
        self.continue_shopping_button.click()
