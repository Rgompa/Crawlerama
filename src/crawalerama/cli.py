"""Command-line interface for crawling, documenting, and generating test cases."""

from __future__ import annotations

import asyncio
import csv
import hashlib
from collections.abc import Callable
from pathlib import Path

import typer
from openai import APIConnectionError, APIStatusError, RateLimitError
from pydantic import ValidationError

from .analysis import FlowAnalyzer
from .config import Settings, ensure_output_dir
from .crawler import AuthorizedCrawler

app = typer.Typer(help="Authorized browser crawling with AI business-flow analysis.", no_args_is_help=True)


def _settings() -> Settings:
    try:
        return Settings()
    except ValidationError as exc:
        raise typer.BadParameter("Set OPENAI_API_KEY in .env or the environment.") from exc


def _run_openai(operation: str, callback: Callable[[], str]) -> str:
    """Run an OpenAI operation and present actionable, non-sensitive failures."""
    try:
        return callback()
    except RateLimitError as exc:
        typer.echo(
            "OpenAI request was not completed: the API key has no available quota or was rate limited. "
            "Add billing credits or wait for the limit to reset, then rerun the command.",
            err=True,
        )
        raise typer.Exit(code=1) from exc
    except APIConnectionError as exc:
        typer.echo(
            f"OpenAI request was not completed while {operation}: check your network connection and retry.",
            err=True,
        )
        raise typer.Exit(code=1) from exc
    except APIStatusError as exc:
        typer.echo(
            f"OpenAI request was not completed while {operation} (HTTP {exc.status_code}). Retry or "
            "check the API key and selected model.",
            err=True,
        )
        raise typer.Exit(code=1) from exc


@app.command()
def crawl(
    start_url: str = typer.Argument(..., help="Application URL you are authorized to crawl."),
    output: Path = typer.Option(Path("artifacts/flows"), help="Directory for Markdown analyses."),
    max_pages: int = typer.Option(25, min=1, max=500),
    confirm_authorized: bool = typer.Option(
        False, "--confirm-authorized", help="Confirm you are authorized to crawl this target."
    ),
) -> None:
    """Crawl an authorized application and write one AI analysis Markdown file per page."""
    if not confirm_authorized:
        raise typer.BadParameter("Pass --confirm-authorized only for a target you are permitted to assess.")

    settings = _settings()
    result = asyncio.run(AuthorizedCrawler(settings, max_pages=max_pages).crawl(start_url))
    analyzer = FlowAnalyzer(settings.openai_api_key, settings.openai_model)
    output = ensure_output_dir(output)

    for index, page in enumerate(result.pages, start=1):
        digest = hashlib.sha256(page.url.encode()).hexdigest()[:10]
        document = output / f"{index:03d}-{digest}.md"
        document.write_text(
            f"# Business Flow: {page.title or page.url}\n\n"
            f"**Source URL:** {page.url}\n\n"
            f"{_run_openai(f'analyzing {page.url}', lambda page=page: analyzer.analyze_page(page))}\n",
            encoding="utf-8",
        )
        typer.echo(f"Wrote {document}")

    if result.skipped_urls:
        (output / "skipped-urls.txt").write_text("\n".join(result.skipped_urls), encoding="utf-8")
    typer.echo(f"Analyzed {len(result.pages)} page(s); skipped {len(result.skipped_urls)} page(s).")


@app.command("testcases")
def testcases(
    source: Path = typer.Argument(Path("artifacts/flows"), help="Markdown file or directory."),
    output: Path = typer.Option(Path("artifacts/test-cases.csv"), help="CSV output path."),
) -> None:
    """Read generated Markdown flow analyses and create a detailed test-case CSV."""
    settings = _settings()
    documents = [source] if source.is_file() else sorted(source.glob("*.md"))
    analyzer = FlowAnalyzer(settings.openai_api_key, settings.openai_model)
    csv_content = _run_openai("generating test cases", lambda: analyzer.generate_test_cases(documents))
    try:
        rows = list(csv.reader(csv_content.splitlines()))
        expected = ["ID", "Title", "Preconditions", "Priority", "Steps", "Expected_Result", "Source"]
        if not rows or rows[0] != expected:
            raise ValueError("AI response did not contain the expected test-case CSV header.")
    except csv.Error as exc:
        raise typer.BadParameter("AI response was not valid CSV; no output was written.") from exc
    output.parent.mkdir(parents=True, exist_ok=True)
    output.write_text(csv_content.rstrip() + "\n", encoding="utf-8")
    typer.echo(f"Wrote {len(rows) - 1} test case(s) to {output}")


if __name__ == "__main__":
    app()
