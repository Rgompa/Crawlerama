"""Text renderings of crawl data for model prompts."""

from __future__ import annotations

from crawlerama.models import CrawlResult, ElementInfo, PageRecord, PageSnapshot


def describe_element(element: ElementInfo) -> str:
    """One compact line, for example: ``[e4] input[type=email] label="Email" name=email``."""
    kind = element.tag + (f"[type={element.type}]" if element.type else "")
    parts = [f"[{element.ref}]", kind]
    if element.role:
        parts.append(f"role={element.role}")
    for key, value in (
        ("text", element.text),
        ("label", element.label),
        ("aria-label", element.aria_label),
        ("placeholder", element.placeholder),
    ):
        if value:
            parts.append(f'{key}="{value}"')
    for key, value in (("name", element.name), ("id", element.dom_id), ("href", element.href)):
        if value:
            parts.append(f"{key}={value}")
    if element.test_id:
        parts.append(element.test_id)
    if element.options:
        parts.append("options=" + " | ".join(element.options))
    if element.disabled:
        parts.append("(disabled)")
    return " ".join(parts)


def render_snapshot(snapshot: PageSnapshot, *, include_text: bool = True) -> str:
    lines = [f"URL: {snapshot.url}", f"Title: {snapshot.title}"]
    if snapshot.headings:
        lines.append("Headings: " + " | ".join(snapshot.headings))
    lines.append("Interactive elements:")
    lines.extend(describe_element(element) for element in snapshot.elements)
    if not snapshot.elements:
        lines.append("(none)")
    if snapshot.truncated:
        lines.append("(more elements exist; only the first ones are listed)")
    if include_text and snapshot.text_excerpt:
        lines.append(f"Visible text: {snapshot.text_excerpt}")
    return "\n".join(lines)


def render_page(page: PageRecord, *, include_text: bool) -> str:
    lines = [
        f"### {page.id}: {page.name}",
        f"Purpose: {page.purpose}",
        "Features: " + "; ".join(page.features),
        "User actions: " + "; ".join(page.user_actions),
        render_snapshot(page.snapshot, include_text=include_text),
    ]
    return "\n".join(lines)


def render_crawl(crawl: CrawlResult, *, include_text: bool = True) -> str:
    """The whole exploration as a document: summary, pages, and the path that was taken."""
    sections = [
        f"## Application summary\n{crawl.app_summary}",
        f"Login during exploration: {crawl.login_status}",
        "## Pages",
        *(render_page(page, include_text=include_text) for page in crawl.pages),
    ]
    steps = ["## Actions taken during exploration (in order)"]
    for action in crawl.actions:
        target = f" on {describe_element(action.element)}" if action.element else ""
        moved = f" -> {action.url_after}" if action.url_after != action.url_before else ""
        steps.append(
            f"{action.step}. [{action.url_before}] {action.action}{target}: {action.detail}{moved}"
        )
    return "\n\n".join(sections) + "\n\n" + "\n".join(steps)
