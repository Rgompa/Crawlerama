"""Test data. Each project keeps its JSON files in ``data/<project>/``.

Tests take their inputs and expected values from here instead of hard-coding them.
Credentials never belong in this folder; they come from the environment (config/settings.py).
"""

from __future__ import annotations

import json
from pathlib import Path
from typing import Any

DATA_DIR = Path(__file__).resolve().parent


def load_data(name: str) -> Any:
    """Return the content of ``data/<name>.json``, e.g. ``load_data("saucedemo/checkout")``."""
    return json.loads((DATA_DIR / f"{name}.json").read_text(encoding="utf-8"))
