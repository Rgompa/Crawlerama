"""Product catalogue and product detail scenarios."""

from __future__ import annotations

import re

import pytest
from playwright.sync_api import Page, expect

from data import load_data
from pages.saucedemo.inventory_page import InventoryPage
from pages.saucedemo.product_page import ProductPage

PRODUCTS = load_data("saucedemo/products")
BACKPACK = PRODUCTS["backpack"]
PRICE = re.compile(r"^\$\d+\.\d{2}$")


@pytest.mark.scenario("TS-005")
def test_product_list_shows_all_products(page: Page) -> None:
    """Every product is listed with a name, a price and an Add to cart button."""
    inventory_page = InventoryPage(page)
    inventory_page.open()

    expect(inventory_page.product_names).to_have_count(PRODUCTS["count"])
    expect(inventory_page.add_to_cart_buttons).to_have_count(PRODUCTS["count"])
    expect(page.get_by_text(PRICE)).to_have_count(PRODUCTS["count"])


@pytest.mark.scenario("TS-006")
def test_sort_by_price_low_to_high(page: Page) -> None:
    """Sorting by ascending price puts the cheapest product first and the dearest last."""
    expected = PRODUCTS["sorting"]["price_low_to_high"]
    inventory_page = InventoryPage(page)
    inventory_page.open()

    inventory_page.sort_by(expected["option"])

    expect(inventory_page.product_names.first).to_have_text(expected["first"])
    expect(inventory_page.product_names.last).to_have_text(expected["last"])


@pytest.mark.scenario("TS-007")
def test_sort_by_name_z_to_a(page: Page) -> None:
    """Sorting by name descending reverses the alphabetical order."""
    expected = PRODUCTS["sorting"]["name_z_to_a"]
    inventory_page = InventoryPage(page)
    inventory_page.open()

    inventory_page.sort_by(expected["option"])

    expect(inventory_page.product_names.first).to_have_text(expected["first"])
    expect(inventory_page.product_names.last).to_have_text(expected["last"])


@pytest.mark.scenario("TS-008")
def test_product_detail_shows_selected_product(page: Page) -> None:
    """The detail page shows the chosen product, and Back to products returns to the list."""
    inventory_page = InventoryPage(page)
    inventory_page.open()

    inventory_page.open_product(BACKPACK["name"])

    product_page = ProductPage(page)
    expect(page).to_have_url(re.compile(r"/inventory-item\.html"))
    expect(page.get_by_text(BACKPACK["name"], exact=True)).to_be_visible()
    expect(page.get_by_text(BACKPACK["price"], exact=True)).to_be_visible()
    expect(product_page.add_to_cart_button).to_be_visible()

    product_page.back_to_products()

    expect(page).to_have_url(re.compile(r"/inventory\.html$"))
