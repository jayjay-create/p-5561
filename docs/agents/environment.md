<!-- devloop: 0.242.0 508737215 -->
# Environment

## Running it

The program is one Python process (Python 3.14, no third-party packages at runtime). It serves the page on 127.0.0.1 only and runs the reminding loop every five minutes and after every change made on the page. So far it connects only a file-backed stand-in for Apple Reminders:

    python3 -m haushalt.daemon --stand-in <folder> [--port 8765]

It prints the address of the page and keeps the terminal window until it is ended with Ctrl-C. The folder is created if missing and holds everything: `data.json`, `reminders.json` (the stand-in: a reminder is ticked off by setting `completed` to true and `completed_at` to a date and time) and `icloud/haushalt/data.json` (the copy). Use a folder outside the repository. Nothing outside it is read or written.

After pulling a change, end the program and start it again. No run costs money.

## Developing

    uv sync
    uv run playwright install chromium
    npm ci

Tests: `uv run pytest tests/unit`, `uv run pytest tests/integration`, `uv run pytest tests/e2e` (in Chromium; each test starts its own server on a free port with temporary folders).

All blocking checks: `make check`. The others: `make scan-deps`, `make scan-code` (both need the network). Rewrite the formatting: `make fmt-write`.

## Installed outside the project

- gitleaks and osv-scanner, the scanners behind `make scan-secrets` and `make scan-deps`, installed as their makers describe; both were on this machine already
- `uv run playwright install chromium` — the browser for the end-to-end tests, in `~/Library/Caches/ms-playwright`

## Language

language: German
language-recorded: 2026-12-28
