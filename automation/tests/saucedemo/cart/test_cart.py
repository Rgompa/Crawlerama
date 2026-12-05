"""Cart scenarios."""

from __future__ import annotations

import re

import pytest
from playwright.sync_api import Page, expect

from data import load_data
from pages.saucedemo.cart_page import CartPage
from pages.saucedemo.inventory_page import InventoryPage

PRODUCTS = load_data("saucedemo/products")
BACKPACK = PRODUCTS["backpack"]


@pytest.mark.scenario("TS-009")
def test_adding_product_updates_cart_badge(page: Page) -> None:
    """Adding a product shows 1 on the cart icon and turns its button into Remove."""
    inventory_page = InventoryPage(page)
    inventory_page.open()

    inventory_page.add_to_cart(BACKPACK["slug"])

    expect(inventory_page.cart_link).to_have_text("1")
    expect(inventory_page.remove_button(BACKPACK["slug"])).to_be_visible()
    expect(inventory_page.add_button(BACKPACK["slug"])).to_be_hidden()


@pytest.mark.scenario("TS-010")
def test_cart_lists_product_and_allows_removal(page: Page) -> None:
    """The cart shows the added product with its price, and Remove takes it out."""
    inventory_page = InventoryPage(page)
    inventory_page.open()
    inventory_page.add_to_cart(BACKPACK["slug"])
    inventory_page.open_cart()

    cart_page = CartPage(page)
    expect(cart_page.item_names).to_have_text([BACKPACK["name"]])
    expect(page.get_by_text(BACKPACK["price"], exact=True)).to_be_visible()

    cart_page.remove(BACKPACK["slug"])

    expect(cart_page.item_names).to_have_count(0)


@pytest.mark.scenario("TS-011")
def test_continue_shopping_returns_to_products(page: Page) -> None:
    """Continue Shopping leads from the cart back to the product list."""
    cart_page = CartPage(page)
    cart_page.open()

    cart_page.continue_shopping()

    expect(page).to_have_url(re.compile(r"/inventory\.html$"))
    expect(InventoryPage(page).product_names).to_have_count(PRODUCTS["count"])
