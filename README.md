# Crawalerama

Crawalerama is a Python command-line workflow for **authorized** browser crawling:

1. Uses Chromium through Playwright to render and discover same-origin pages.
2. Optionally signs in using credentials and selectors that *you explicitly provide*.
3. Sends redacted rendered content to OpenAI to create one detailed Markdown business-flow analysis per page.
4. Reads the Markdown analyses and creates a structured test-case CSV.

It is inspired by the browser-crawling workflow of Firecrawl, but it is a standalone local Python implementation—not a Firecrawl distribution or API replacement.

## Security and authorization

- Run this only against applications you own or are expressly authorized to test.
- The tool does **not** discover, extract, guess, or bypass usernames, passwords, MFA, CAPTCHAs, or access controls. Provide a dedicated test account through local environment variables.
- The rendered page content is sent to OpenAI for analysis. Review scope and data-handling obligations before crawling environments containing sensitive or regulated data.
- Crawls stay on the start URL's origin and are bounded by `--max-pages`. Use a non-production environment and a low page limit first.

## Setup

Create and activate a Python 3.11+ virtual environment, then install the package and the Chromium browser used by Playwright:

    python -m pip install -e ".[dev]"
    python -m playwright install chromium

Copy [.env.example](.env.example) to `.env`, then set `OPENAI_API_KEY` and, if needed, the login configuration. Keep `.env` out of source control.

## Crawl and analyze

This command requires an explicit authorization confirmation and creates Markdown documents in `artifacts/flows`:

    crawalerama crawl https://your-authorized-app.example --confirm-authorized --max-pages 20

For an authenticated crawl, set `CRAWLER_LOGIN_URL`, `CRAWLER_USERNAME`, `CRAWLER_PASSWORD`, and selectors appropriate to your own login form. Login completes only through those configured selectors; an MFA or CAPTCHA flow must be completed via a supported pre-authenticated storage-state enhancement in a future release.

## Generate test cases

After reviewing the Markdown analyses, generate the CSV:

    crawalerama testcases artifacts/flows --output artifacts/test-cases.csv

The result contains: `ID`, `Title`, `Preconditions`, `Priority`, `Steps`, `Expected_Result`, and `Source`. Steps are numbered within one CSV field, separated by ` | `.

## Development checks

    ruff check .
    pytest
