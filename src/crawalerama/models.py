"""Data types exchanged between crawl, analysis, and export stages."""

from dataclasses import dataclass


@dataclass(frozen=True)
class PageCapture:
    """Non-sensitive rendered page data used for business-flow analysis."""

    url: str
    title: str
    text: str
    links: tuple[str, ...]


@dataclass(frozen=True)
class CrawlResult:
    """Output of an authorized crawl."""

    pages: tuple[PageCapture, ...]
    skipped_urls: tuple[str, ...]
