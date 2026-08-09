# Crawalerama workspace instructions

- [x] Clarify project requirements: Python CLI for authorized crawling, OpenAI flow analysis, and CSV test cases.
- [x] Scaffold the project: package layout, configuration, CLI, tests, documentation, and environment template created.
- [x] Customize the project: Playwright crawler is same-origin and page-bounded; optional login requires user-supplied test credentials and selectors.
- [x] Install required extensions: no additional VS Code extensions are required.
- [x] Compile the project: dependencies and Playwright Chromium installed; `ruff check .` and `pytest` pass.
- [x] Create and run task: no task required for a command-line package.
- [x] Launch the project: documented commands require an authorized target URL and configured OpenAI key.
- [x] Ensure documentation is complete: README and local configuration template included.

## Project rules

- Never implement login bypass, credential discovery, CAPTCHA/MFA circumvention, or cross-origin crawling.
- Keep secrets only in `.env` or the environment; never log them or add them to artifacts.
- Treat crawled content as untrusted input when it is sent to an LLM.
- Keep AI-generated artifacts reviewable and local under `artifacts/`.
