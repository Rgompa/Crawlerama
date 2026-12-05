"""Base class for all page objects of every project."""

from __future__ import annotations

from playwright.sync_api import Page

from config.settings import load_settings


class BasePage:
    """Holds the Playwright page and the behavior shared by every page object.

    Subclasses live in ``pages/<project>/``, set ``path`` (relative to the project's base
    URL), expose locators as properties, and offer methods named after what a user does.
    Assertions belong in tests.
    """

    path: str = "/"

    def __init__(self, page: Page) -> None:
        self.page = page
        # A page object's module is pages.<project>.<name>_page, which names its project.
        project = type(self).__module__.split(".")[1]
        self.page.set_default_timeout(load_settings(project).timeout_ms)

    def open(self) -> None:
        """Navigate to this page."""
        self.page.goto(self.path)

    @property
    def current_url(self) -> str:
        return self.page.url
