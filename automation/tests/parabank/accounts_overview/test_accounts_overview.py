"""The accounts overview a customer sees after signing in."""

from __future__ import annotations

import re

import pytest
from playwright.sync_api import Page, expect

from data import load_data
from pages.parabank.accounts_overview_page import AccountsOverviewPage

OVERVIEW = load_data("parabank/accounts_overview")


@pytest.mark.scenario("TS-005")
def test_overview_lists_accounts_with_balances_and_total(page: Page) -> None:
    """Every account shows a balance and an available amount as currency, above a total."""
    overview = AccountsOverviewPage(page)
    overview.open()
    currency = re.compile(OVERVIEW["currency_pattern"])

    expect(overview.heading(OVERVIEW["heading"])).to_be_visible()
    expect(overview.account_rows.first).to_be_visible()
    for row in overview.account_rows.all():
        amounts = overview.amount_cells(row)
        expect(amounts).to_have_count(2)
        expect(amounts.nth(0)).to_have_text(currency)
        expect(amounts.nth(1)).to_have_text(currency)
    total = overview.total_row(OVERVIEW["total_label"])
    expect(total).to_be_visible()
    expect(overview.amount_cells(total).first).to_have_text(currency)
