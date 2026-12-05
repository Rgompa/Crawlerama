"""Page object for the product list."""

from __future__ import annotations

from playwright.sync_api import Locator

from pages.base_page import BasePage


class InventoryPage(BasePage):
    """The product catalogue shown after signing in."""

    path = "/inventory.html"

    @property
    def product_names(self) -> Locator:
        return self.page.locator('[data-test$="-title-link"]')

    @property
    def add_to_cart_buttons(self) -> Locator:
        return self.page.locator('[data-test^="add-to-cart"]')

    @property
    def sort_dropdown(self) -> Locator:
        return self.page.locator('[data-test="product-sort-container"]')

    @property
    def cart_link(self) -> Locator:
        return self.page.locator('[data-test="shopping-cart-link"]')

    @property
    def menu_button(self) -> Locator:
        return self.page.get_by_role("button", name="Open Menu")

    @property
    def logout_link(self) -> Locator:
        return self.page.locator('[data-test="logout-sidebar-link"]')

    def add_button(self, product_slug: str) -> Locator:
        """The Add to cart button of a product, e.g. ``sauce-labs-backpack``."""
        return self.page.locator(f'[data-test="add-to-cart-{product_slug}"]')

    def remove_button(self, product_slug: str) -> Locator:
        """The Remove button a product shows once it is in the cart."""
        return self.page.locator(f'[data-test="remove-{product_slug}"]')

    def sort_by(self, label: str) -> None:
        self.sort_dropdown.select_option(label=label)

    def add_to_cart(self, product_slug: str) -> None:
        self.add_button(product_slug).click()

    def open_product(self, name: str) -> None:
        self.product_names.filter(has_text=name).click()

    def open_cart(self) -> None:
        self.cart_link.click()

    def logout(self) -> None:
        self.menu_button.click()
        self.logout_link.click()
