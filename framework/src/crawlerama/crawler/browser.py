"""A single Playwright browser tab, exposed as the small set of actions the explorer needs."""

from __future__ import annotations

import contextlib
from types import TracebackType
from urllib.parse import urldefrag, urlsplit

from playwright.async_api import Browser, BrowserContext, Page, Playwright, async_playwright
from playwright.async_api import Error as PlaywrightError

from crawlerama.models import ElementInfo, PageSnapshot

REF_ATTRIBUTE = "data-crawl-ref"

# Tags every visible interactive element with a short reference and returns a description
# of the page. Input values are deliberately not read, so typed secrets never leave the page.
_SNAPSHOT_SCRIPT = """
(maxElements) => {
  const REF = 'data-crawl-ref';
  document.querySelectorAll('[' + REF + ']').forEach((el) => el.removeAttribute(REF));
  const clean = (value, limit) => (value || '').replace(/\\s+/g, ' ').trim().slice(0, limit);
  const isVisible = (el) => {
    const box = el.getBoundingClientRect();
    if (box.width < 1 || box.height < 1) return false;
    const style = getComputedStyle(el);
    return style.visibility !== 'hidden' && style.display !== 'none';
  };
  const labelOf = (el) => {
    if (el.labels && el.labels.length) return clean(el.labels[0].innerText, 80);
    const ids = el.getAttribute('aria-labelledby');
    if (!ids) return '';
    const parts = ids.split(/\\s+/).map((id) => (document.getElementById(id) || {}).innerText);
    return clean(parts.join(' '), 80);
  };
  const TEST_ID_ATTRIBUTES = ['data-testid', 'data-test-id', 'data-test', 'data-cy', 'data-qa'];
  const SELECTOR = [
    'a[href]', 'button', 'input:not([type="hidden"])', 'select', 'textarea', 'summary',
    '[role="button"]', '[role="link"]', '[role="tab"]', '[role="menuitem"]',
    '[role="checkbox"]', '[role="radio"]', '[role="switch"]', '[role="combobox"]',
    '[role="option"]', '[contenteditable="true"]', '[onclick]',
  ].join(', ');

  const elements = [];
  let truncated = false;
  for (const el of document.querySelectorAll(SELECTOR)) {
    if (!isVisible(el)) continue;
    if (elements.length >= maxElements) { truncated = true; break; }
    const ref = 'e' + (elements.length + 1);
    el.setAttribute(REF, ref);
    const tag = el.tagName.toLowerCase();
    const type = clean(el.getAttribute('type'), 30).toLowerCase();
    const isButtonInput = tag === 'input' && ['submit', 'button', 'reset'].includes(type);
    const testAttribute = TEST_ID_ATTRIBUTES.find((name) => el.hasAttribute(name)) || '';
    elements.push({
      ref,
      tag,
      type,
      role: clean(el.getAttribute('role'), 30),
      text: clean(isButtonInput ? el.value : el.innerText, 80),
      label: labelOf(el),
      aria_label: clean(el.getAttribute('aria-label'), 80),
      placeholder: clean(el.getAttribute('placeholder'), 80),
      name: clean(el.getAttribute('name'), 60),
      dom_id: clean(el.id, 60),
      test_id: testAttribute ? testAttribute + '=' + clean(el.getAttribute(testAttribute), 60) : '',
      href: tag === 'a' ? el.href : '',
      options: tag === 'select'
        ? Array.from(el.options).slice(0, 12).map((option) => clean(option.text, 40))
        : [],
      disabled: Boolean(el.disabled) || el.getAttribute('aria-disabled') === 'true',
    });
  }
  const headings = Array.from(document.querySelectorAll('h1, h2, h3'))
    .filter(isVisible)
    .slice(0, 20)
    .map((el) => clean(el.innerText, 100))
    .filter(Boolean);
  return {
    url: location.href,
    title: clean(document.title, 150),
    headings,
    text_excerpt: clean(document.body ? document.body.innerText : '', 2000),
    elements,
    truncated,
  };
}
"""


class BrowserActionError(Exception):
    """An action could not be carried out; the message is written for the exploring model."""


def origin_of(url: str) -> str:
    parts = urlsplit(url)
    return f"{parts.scheme}://{parts.netloc}".lower()


def normalize_url(url: str) -> str:
    """Identity of a page for de-duplication: the URL without its fragment or trailing slash."""
    return urldefrag(url).url.rstrip("/")


class BrowserSession:
    """Owns the browser for one exploration. Use as an async context manager."""

    def __init__(
        self,
        start_url: str,
        *,
        headless: bool = True,
        timeout_ms: int = 20_000,
        max_elements: int = 150,
    ) -> None:
        self.start_url = start_url
        self._headless = headless
        self._timeout_ms = timeout_ms
        self._max_elements = max_elements
        # Origins that count as "inside the application". The start origin, plus wherever
        # the first load redirects to (typically a single sign-on page).
        self.trusted_origins = {origin_of(start_url)}
        self.last_snapshot: PageSnapshot | None = None
        self._closed_popups: list[str] = []
        self._playwright: Playwright | None = None
        self._browser: Browser | None = None
        self._context: BrowserContext | None = None
        self._page: Page | None = None

    async def __aenter__(self) -> BrowserSession:
        await self.start()
        return self

    async def start(self) -> None:
        self._playwright = await async_playwright().start()
        self._browser = await self._playwright.chromium.launch(headless=self._headless)
        self._context = await self._browser.new_context(viewport={"width": 1440, "height": 900})
        self._context.set_default_timeout(self._timeout_ms)
        self._page = await self._context.new_page()
        # Native dialogs would block every later action; dismissing is the non-destructive choice.
        self._page.on("dialog", lambda dialog: dialog.dismiss())
        self._context.on("page", self._on_new_page)

    async def __aexit__(
        self,
        exc_type: type[BaseException] | None,
        exc: BaseException | None,
        traceback: TracebackType | None,
    ) -> None:
        await self.close()

    async def close(self) -> None:
        browser, playwright = self._browser, self._playwright
        self._browser = self._playwright = None
        if browser is not None:
            await browser.close()
        if playwright is not None:
            await playwright.stop()

    @property
    def page(self) -> Page:
        if self._page is None:
            raise RuntimeError("BrowserSession is not started")
        return self._page

    @property
    def url(self) -> str:
        return self.page.url

    def is_trusted(self, url: str) -> bool:
        return origin_of(url) in self.trusted_origins

    def element(self, ref: str) -> ElementInfo | None:
        if self.last_snapshot is None:
            return None
        return next((item for item in self.last_snapshot.elements if item.ref == ref), None)

    # ------------------------------------------------------------------ actions

    async def open_start(self) -> None:
        try:
            await self.page.goto(self.start_url, wait_until="domcontentloaded")
        except PlaywrightError as error:
            raise BrowserActionError(f"Could not open {self.start_url}: {_brief(error)}") from error
        await self._settle()
        self.trusted_origins.add(origin_of(self.page.url))

    async def navigate(self, url: str) -> str:
        if not self.is_trusted(url):
            raise BrowserActionError(f"{url} is outside the application and was not opened.")
        try:
            await self.page.goto(url, wait_until="domcontentloaded")
        except PlaywrightError as error:
            raise BrowserActionError(f"Navigation failed: {_brief(error)}") from error
        return await self._after_action(f"Opened {url}.")

    async def click(self, ref: str) -> str:
        locator = self._locate(ref)
        try:
            await locator.click(timeout=8_000)
        except PlaywrightError as error:
            raise BrowserActionError(f"Click on {ref} failed: {_brief(error)}") from error
        return await self._after_action(f"Clicked {ref}.")

    async def type_text(self, ref: str, text: str, *, press_enter: bool = False) -> str:
        locator = self._locate(ref)
        try:
            await locator.fill(text, timeout=8_000)
            if press_enter:
                await locator.press("Enter")
        except PlaywrightError as error:
            raise BrowserActionError(f"Typing into {ref} failed: {_brief(error)}") from error
        return await self._after_action(f"Filled {ref}.")

    async def select_option(self, ref: str, option: str) -> str:
        locator = self._locate(ref)
        try:
            await locator.select_option(label=option, timeout=8_000)
        except PlaywrightError as error:
            raise BrowserActionError(f"Selecting on {ref} failed: {_brief(error)}") from error
        return await self._after_action(f"Selected '{option}' on {ref}.")

    async def go_back(self) -> str:
        try:
            await self.page.go_back(wait_until="domcontentloaded")
        except PlaywrightError as error:
            raise BrowserActionError(f"Going back failed: {_brief(error)}") from error
        return await self._after_action("Went back.")

    async def snapshot(self) -> PageSnapshot:
        try:
            raw = await self.page.evaluate(_SNAPSHOT_SCRIPT, self._max_elements)
        except PlaywrightError:
            # The page navigated while the script ran; wait for it and read the new page.
            await self._settle()
            raw = await self.page.evaluate(_SNAPSHOT_SCRIPT, self._max_elements)
        self.last_snapshot = PageSnapshot.model_validate(raw)
        return self.last_snapshot

    # ----------------------------------------------------------------- internals

    def _locate(self, ref: str):
        if self.element(ref) is None:
            raise BrowserActionError(
                f"No element {ref} in the latest snapshot. References are only valid for the "
                "most recent snapshot."
            )
        return self.page.locator(f'[{REF_ATTRIBUTE}="{ref}"]').first

    async def _on_new_page(self, popup: Page) -> None:
        if popup is self._page:
            return
        # Exploration stays in one tab; remember where the new tab pointed, then close it.
        with contextlib.suppress(PlaywrightError):
            await popup.wait_for_load_state("domcontentloaded", timeout=5_000)
        self._closed_popups.append(popup.url)
        await popup.close()

    async def _settle(self) -> None:
        try:
            await self.page.wait_for_load_state("domcontentloaded")
            await self.page.wait_for_load_state("networkidle", timeout=3_000)
        except PlaywrightError:
            pass  # pages that poll never go idle; the short pause below is enough
        await self.page.wait_for_timeout(250)

    async def _after_action(self, message: str) -> str:
        await self._settle()
        notes = [message]
        if self._closed_popups:
            opened = ", ".join(self._closed_popups)
            self._closed_popups.clear()
            notes.append(
                f"That opened a new tab ({opened}), which was closed. Use navigate to visit "
                "it if it belongs to the application."
            )
        if not self.is_trusted(self.page.url):
            left_for = self.page.url
            try:
                await self.page.go_back(wait_until="domcontentloaded")
                await self._settle()
            except PlaywrightError:
                await self.page.goto(self.start_url, wait_until="domcontentloaded")
                await self._settle()
            notes.append(f"That led outside the application ({left_for}), so the browser returned.")
        return " ".join(notes)


def _brief(error: Exception) -> str:
    return str(error).strip().splitlines()[0][:300]
