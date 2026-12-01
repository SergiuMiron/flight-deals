# flight-deals

Personal cheap-flight and stay finder, Iasi (IAS) first. Full spec: `PROMPT.md`. Status: `docs/PROGRESS.md`.

## Start of every session
1. Read `docs/PROGRESS.md` (it's short). Don't re-explore the whole repo. Open only the files the task needs.
2. Work on **one phase** per session. At the end, update PROGRESS.md: done / decisions / next.

## Commands
- Install: `uv sync`
- Test: `uv run pytest -q` (single file: `uv run pytest tests/test_x.py -q`)
- Lint/format: `uv run ruff check --fix . ; uv run ruff format .`
- CLI: `uv run deals --help`

## Rules
- Tests never hit the network. Use the recorded JSON in `tests/fixtures/`.
- Keep business logic in `src/deals/rules/` as pure functions. Providers only fetch and map data.
- Each new provider implements `providers/*/base.py`. A failing provider logs the error and returns `[]`.
- Money is `Decimal` EUR. Times are stored in UTC and shown in Europe/Bucharest.
- Secrets live only in `.env`. Never print or log them, and never commit `.env`.
- The app never books, pays or logs in on a site. It only shows deep links.
- No scraping that breaks a site's ToS. Use an official, affiliate or aggregator API, or a deep link.
- Windows host: use PowerShell-compatible commands in docs and scripts.
