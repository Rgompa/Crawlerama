# Crawlerama

Point Crawlerama at a web application and it will:

1. **Explore it.** An AI model drives a real Chromium browser (Playwright), signs in with the
   credentials you provide, and documents up to *N* distinct pages or views (10 by default).
2. **Propose high-level test scenarios** for the functionality it found.
3. **Wait for your review.** You approve, reject or edit every scenario in the web UI.
4. **Generate an automation suite** for the approved scenarios: pytest + Playwright, with
   page objects, test data, fixtures and one test per scenario, in a fixed folder standard.
   Every application is a *project* with its own sub-folders, so you can analyze many sites
   side by side.
5. **Run the suite** and show the results per scenario, with an HTML report and traces.

> Only use Crawlerama on applications you own or are explicitly authorized to test, and
> prefer a test environment with a dedicated test account.

## Setup

Requires Python 3.11+.

```bash
python -m venv .venv && source .venv/bin/activate
pip install -e "framework[dev]"
playwright install chromium
```

No API key is needed in the default mode: the thinking is done by the chat assistant you
already use (Claude Code or GitHub Copilot Chat), connected through Crawlerama's MCP server.

### Connect your chat assistant

The repository ships both configurations, pointing at `.venv/bin/python`:

- **Claude Code**: [.mcp.json](.mcp.json). Start a new Claude Code session in this folder and
  approve the `crawlerama` server when asked.
- **VS Code Copilot Chat**: [.vscode/mcp.json](.vscode/mcp.json). Open Copilot Chat in
  *Agent* mode and start the `crawlerama` server from the tools list.

If the application under test needs sign-in, either type the credentials into the web UI
form, or put them in `.env` so runs started from chat can use them:

```
SAUCEDEMO_USERNAME=...          # per project: the project name in upper case
SAUCEDEMO_PASSWORD=...
CRAWLERAMA_APP_USERNAME=...     # used by any project without variables of its own
CRAWLERAMA_APP_PASSWORD=...
```

Never paste the password into the chat. The assistant only ever types a placeholder.

## Use

In the chat window:

> Explore https://app.example.com with Crawlerama, up to 10 pages.

The project is named after the site (`app_example` here; `https://www.saucedemo.com` becomes
`saucedemo`). To choose the name yourself, say so: "… as project `billing`". Exploring a site
again under the same project regenerates that project's suite and leaves every other
project alone.

The assistant starts the web application if it is not running, explores the site, and
proposes scenarios. Then:

1. **Review** at <http://127.0.0.1:8000>: approve or reject each scenario (edit any of them
   first). You can also state your decisions in chat. The assistant cannot proceed until every
   scenario has a decision and at least one is approved.
2. Tell the assistant to continue. It writes the automation suite; read the code in the
   file viewer.
3. **Run tests** from the UI or by asking the assistant. Results appear per scenario; the
   HTML report opens in a new tab.

You can also start in the web UI (`crawlerama`, then **New exploration**) and hand over with
"Continue Crawlerama run `<id>`"; the UI shows the exact phrase whenever it is waiting.

The suites are written to [automation/](automation/) (see the standard below) and run on
their own:

```bash
cd automation
pytest                               # every project, headless
pytest tests/saucedemo               # one project
pytest tests/saucedemo/checkout      # one feature of it
pytest tests/saucedemo --headed      # watch the browser
```

### Unattended mode (optional, needs Claude API access)

Set `CRAWLERAMA_DRIVER=api` and Crawlerama calls the Claude API itself, with no chat
assistant involved: the web UI alone runs every step. Provide credentials with
`ant auth login` or `ANTHROPIC_API_KEY` in `.env`.

## Configuration

Environment variables or `.env` (see [.env.example](.env.example)):

| Variable | Default | Meaning |
|---|---|---|
| `CRAWLERAMA_DRIVER` | `assistant` | `assistant`: a chat assistant does the thinking; `api`: Crawlerama calls the Claude API |
| `<PROJECT>_USERNAME` / `<PROJECT>_PASSWORD` | empty | Sign-in for one project's application (project name in upper case) |
| `CRAWLERAMA_APP_USERNAME` / `CRAWLERAMA_APP_PASSWORD` | empty | Sign-in for projects without variables of their own |
| `CRAWLERAMA_MODEL` | `claude-fable-5-2` | Claude model, in `api` mode |
| `CRAWLERAMA_CRAWL_EFFORT` | `medium` | Reasoning effort while exploring, in `api` mode |
| `CRAWLERAMA_GENERATION_EFFORT` | `high` | Reasoning effort for scenarios and scripts, in `api` mode |
| `CRAWLERAMA_HOST` / `CRAWLERAMA_PORT` | `127.0.0.1` / `8000` | Where the web UI listens |
| `CRAWLERAMA_WORKSPACE_DIR` | `workspace` | Where run data (exploration results, scenarios, decisions) is stored |
| `CRAWLERAMA_SUITE_DIR` | `automation` | Where the automation suites are generated |
| `CRAWLERAMA_TEST_TIMEOUT_SECONDS` | `1800` | Upper limit for one test run |

## Repository layout

The solution and what it generates are kept apart:

```
framework/               the solution: web app, MCP server, generator, runner
automation/              everything generated: the automation suites, per project
workspace/               run data: exploration results, scenarios, decisions (git-ignored)
.mcp.json, .vscode/      chat assistant connections
.env                     your settings and credentials (git-ignored)
```

```
framework/
  pyproject.toml
  src/crawlerama/
    __main__.py            starts the web server
    mcp_server.py          MCP server: the tools a chat assistant uses to drive a run
    config.py              settings
    models.py              domain models (run, pages, scenarios, results), project naming
    storage.py             JSON persistence, one directory per run
    ai/
      client.py            Anthropic SDK wrapper (model, effort, fallbacks, errors)
      prompts.py           every prompt in one place
    crawler/
      browser.py           Playwright session: page snapshots and safe actions
      explorer.py          exploration session and tools; the Claude API loop for `api` mode
      formatting.py        renders crawl data for prompts
    scenarios/
      generator.py         exploration -> high-level test scenarios
    automation/
      generator.py         approved scenarios -> a project's suite; layout validation
      runner.py            runs one project's tests, parses the results
      templates/shared/    files all projects share (created in automation/ when missing)
      templates/project/   the conftest every project gets
    services/
      pipeline.py          run state machine and background work
    api/
      app.py, routes.py, schemas.py     FastAPI application
      assistant.py         what each assistant tool does and tells the assistant next
    frontend/              the web UI (static HTML, CSS, ES modules; no build step)
  selftests/               Crawlerama's own tests
    unit/                  storage, validation, result parsing, API workflow (no network)
    integration/           real browser against a bundled demo site
```

## Automation suite standard

Every application under test is a **project**. All projects live in `automation/`, and each
has its own sub-folder in every area. The generator enforces this: a file outside its
project's folders, or a test outside a feature folder, is rejected.

```
automation/
  config/     all configuration
                settings.py                      shared loader: base URL, credentials, timeouts
                <project>/environment.json       that project's non-secret defaults
                <project>/generated_files.json   the files the generator wrote last time
  data/       all data used in the tests
                <project>/<name>.json            read with load_data("<project>/<name>")
  pages/      all page objects
                base_page.py                     shared base class
                <project>/<name>_page.py         one per page or view
  tests/      all tests
                conftest.py                      shared hooks
                <project>/conftest.py            that project's fixtures: settings, signed-in
                                                 `page`, `anonymous_page`
                <project>/<feature>/test_*.py    one sub-folder per functionality or feature
  reports/    created by a run (git-ignored)
                <project>/                       JUnit XML, HTML report, log, traces
  pytest.ini, ruff.toml, requirements.txt, README.md
```

For example, after exploring two sites:

```
automation/tests/saucedemo/login/test_login.py      automation/tests/billing/invoices/test_invoices.py
automation/pages/saucedemo/login_page.py            automation/pages/billing/invoice_page.py
automation/data/saucedemo/users.json                automation/data/billing/invoices.json
automation/config/saucedemo/environment.json        automation/config/billing/environment.json
automation/reports/saucedemo/report.html            automation/reports/billing/report.html
```

Rules the generated code follows:

- Tests contain no literal test data; inputs and expected values come from `data/<project>/`.
  Credentials are never test data: they come from the environment through `settings`.
- Page objects hold locators and actions and no assertions; tests never use raw selectors.
- Each test is tagged `@pytest.mark.scenario("TS-…")`, one test per approved scenario.
- A project never imports from another project's folders.
- Generating again replaces the files listed in that project's `generated_files.json` and
  nothing else: other projects are untouched, hand-written tests, pages and data are kept,
  and existing shared files (`base_page.py`, `settings.py`, the conftests) are never
  overwritten.

`automation/` has no dependency on `framework/`: with `requirements.txt` installed it can be
moved to its own repository or run in CI as it is.

## How credentials and safety are handled

- The password is kept in memory only (or in your own `.env`). Crawlerama never writes it to
  disk and never sends it to the model: the model types a placeholder and the real value is substituted locally, only into
  password fields, and only inside the application under test. After a restart the UI asks
  for the credentials again before running tests.
- The explorer stays on the application's own origin, works in a single tab, and is told
  not to submit anything that creates, changes or deletes data, nor to sign out.
- Page content is sent to the model for analysis: in assistant mode that is your chat
  assistant's provider, in `api` mode the Claude API. Do not explore environments whose data
  you may not share.
- In assistant mode the chat assistant reads page content while it also has its other tools
  (files, terminal). Content is marked as untrusted, but only explore applications you trust
  not to contain text written to manipulate an AI assistant.
- Generated tests are AI-written code that runs on your machine. Read them in the file
  viewer (or your editor) before running.
- The server listens on localhost only. If you change `CRAWLERAMA_HOST`, put it behind
  your own authentication.

## Limitations

- Sign-in that needs a CAPTCHA, a one-time code or an email link cannot be completed.
- Content inside iframes and closed shadow roots is not described to the explorer.
- Generated suites sign in once per session and reuse cookies and local storage.
- Tests for flows that change data are written from what was observed, without having
  submitted those forms; expect to tune their assertions after the first run.

## Development

```bash
cd framework
ruff check . && ruff format --check .
pytest                      # Crawlerama's own tests; integration needs Chromium
pytest -m "not browser"     # fast tests only
```
