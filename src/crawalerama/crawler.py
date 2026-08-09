"""Playwright crawler constrained to an authorized origin and page limit."""

from __future__ import annotations

from collections import deque
from urllib.parse import urldefrag, urlparse

from playwright.async_api import BrowserContext, Page, async_playwright

from .config import Settings
from .models import CrawlResult, PageCapture


class AuthorizedCrawler:
    """Crawl public or user-authorized pages without attempting auth bypasses."""

    def __init__(self, settings: Settings, max_pages: int = 25) -> None:
        self.settings = settings
        self.max_pages = max_pages

    async def crawl(self, start_url: str) -> CrawlResult:
        origin = self._origin(start_url)
        pending = deque([self._normalize_url(start_url)])
        visited: set[str] = set()
        pages: list[PageCapture] = []
        skipped: list[str] = []

        async with async_playwright() as playwright:
            browser = await playwright.chromium.launch(headless=True)
            context = await browser.new_context()
            try:
                if self.settings.has_login_configuration():
                    await self._login(context)

                page = await context.new_page()
                while pending and len(pages) < self.max_pages:
                    url = pending.popleft()
                    if url in visited:
                        continue
                    visited.add(url)
                    try:
                        await page.goto(url, wait_until="networkidle", timeout=30_000)
                        capture = await self._capture(page)
                        pages.append(capture)
                        for link in capture.links:
                            if self._origin(link) == origin and link not in visited:
                                pending.append(link)
                    except Exception as exc:  # Page errors should not abort the authorized crawl.
                        skipped.append(f"{url}: {type(exc).__name__}: {exc}")
            finally:
                await browser.close()

        return CrawlResult(tuple(pages), tuple(skipped))

    async def _login(self, context: BrowserContext) -> None:
        """Perform only the explicitly configured login journey."""
        page = await context.new_page()
        try:
            await page.goto(self.settings.crawler_login_url or "", wait_until="networkidle")
            await page.locator(self.settings.crawler_username_selector).fill(
                self.settings.crawler_username or ""
            )
            await page.locator(self.settings.crawler_password_selector).fill(
                self.settings.crawler_password or ""
            )
            await page.locator(self.settings.crawler_submit_selector).click()
            await page.wait_for_load_state("networkidle")
        finally:
            await page.close()

    async def _capture(self, page: Page) -> PageCapture:
        text = (await page.locator("body").inner_text())[:40_000]
        raw_links = await page.locator("a[href]").evaluate_all(
            "elements => elements.map(element => element.href)"
        )
        links = tuple(sorted({self._normalize_url(link) for link in raw_links if link}))
        return PageCapture(url=page.url, title=await page.title(), text=text, links=links)

    @staticmethod
    def _normalize_url(url: str) -> str:
        return urldefrag(url)[0].rstrip("/") or url

    @staticmethod
    def _origin(url: str) -> str:
        parsed = urlparse(url)
        return f"{parsed.scheme}://{parsed.netloc}"
