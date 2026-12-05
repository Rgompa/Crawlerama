"""Page object for a product detail page."""

from __future__ import annotations

from playwright.sync_api import Locator

from pages.base_page import BasePage


class ProductPage(BasePage):
    """Details of a single product. Reached from the product list, so it has no fixed path."""

    @property
    def add_to_cart_button(self) -> Locator:
        return self.page.locator('[data-test="add-to-cart"]')

    @property
    def back_button(self) -> Locator:
        return self.page.locator('[data-test="back-to-products"]')

    def back_to_products(self) -> None:
        self.back_button.click()
