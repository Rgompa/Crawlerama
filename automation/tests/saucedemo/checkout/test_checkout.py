"""Checkout scenarios."""

from __future__ import annotations

import re

import pytest
from playwright.sync_api import Page, expect

from data import load_data
from pages.saucedemo.cart_page import CartPage
from pages.saucedemo.checkout_information_page import CheckoutInformationPage
from pages.saucedemo.checkout_overview_page import CheckoutOverviewPage
from pages.saucedemo.inventory_page import InventoryPage

BACKPACK = load_data("saucedemo/products")["backpack"]
CHECKOUT = load_data("saucedemo/checkout")
OVERVIEW_URL = re.compile(r"/checkout-step-two\.html$")


def start_checkout_with_backpack(page: Page) -> CheckoutInformationPage:
    """Add the backpack to an empty cart and go to the first checkout step."""
    inventory_page = InventoryPage(page)
    inventory_page.open()
    inventory_page.add_to_cart(BACKPACK["slug"])
    inventory_page.open_cart()
    CartPage(page).checkout()
    return CheckoutInformationPage(page)


def go_to_overview_with_backpack(page: Page) -> CheckoutOverviewPage:
    """Take the backpack through checkout up to the order overview."""
    buyer = CHECKOUT["buyer"]
    information_page = start_checkout_with_backpack(page)
    information_page.fill_details(buyer["first_name"], buyer["last_name"], buyer["postal_code"])
    information_page.continue_to_overview()
    return CheckoutOverviewPage(page)


@pytest.mark.scenario("TS-012")
def test_overview_shows_item_and_totals(page: Page) -> None:
    """The overview lists the backpack with its item total, tax and total."""
    expected = CHECKOUT["overview"]
    overview_page = go_to_overview_with_backpack(page)

    expect(page).to_have_url(OVERVIEW_URL)
    expect(overview_page.item_names).to_have_text([BACKPACK["name"]])
    expect(overview_page.summary_line(expected["item_total"])).to_be_visible()
    expect(overview_page.summary_line(expected["tax"])).to_be_visible()
    expect(overview_page.summary_line(expected["total"])).to_be_visible()


@pytest.mark.scenario("TS-013")
def test_checkout_information_is_required(page: Page) -> None:
    """Continuing with empty buyer details keeps the user on the step with an error."""
    information_page = start_checkout_with_backpack(page)

    information_page.continue_to_overview()

    expect(information_page.error_message).to_be_visible()
    expect(page).to_have_url(re.compile(r"/checkout-step-one\.html$"))


@pytest.mark.scenario("TS-014")
def test_order_can_be_completed(page: Page) -> None:
    """Finishing the order leaves the overview and empties the cart."""
    overview_page = go_to_overview_with_backpack(page)

    overview_page.finish()

    # The confirmation page was not explored, so this checks only what must be true after
    # a completed order: the overview is gone and the cart no longer counts an item.
    expect(page).not_to_have_url(OVERVIEW_URL)
    expect(overview_page.finish_button).to_be_hidden()
    expect(InventoryPage(page).cart_link).not_to_have_text("1")


@pytest.mark.scenario("TS-015")
def test_cancel_from_overview_keeps_cart(page: Page) -> None:
    """Cancelling on the overview leaves checkout without placing the order."""
    overview_page = go_to_overview_with_backpack(page)

    overview_page.cancel()

    expect(page).not_to_have_url(OVERVIEW_URL)
    expect(InventoryPage(page).cart_link).to_have_text("1")
