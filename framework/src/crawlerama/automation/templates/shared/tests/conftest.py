"""Hooks shared by every project. Each project's fixtures are in tests/<project>/conftest.py."""

from __future__ import annotations

import pytest


def pytest_collection_modifyitems(items: list[pytest.Item]) -> None:
    """Publish each test's scenario id in the JUnit report so results map back to scenarios."""
    for item in items:
        marker = item.get_closest_marker("scenario")
        if marker and marker.args:
            item.user_properties.append(("scenario_id", str(marker.args[0])))
