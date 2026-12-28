---
runner: make
all: check
---

<!-- devloop: 0.242.0 508737215 -->
# Checks

| Class | Per-file | Whole | Files | Duration | Blocking | Status |
|---|---|---|---|---|---|---|
| format | fmt-file | fmt | haushalt/**/*.py, tests/**/*.py, haushalt/static/*.js, haushalt/static/*.css | <1s | yes | filled |
| lint | lint-file | lint | haushalt/**/*.py, tests/**/*.py, haushalt/static/*.js, haushalt/static/*.css | 1s | yes | filled |
| types | - | types | haushalt/**/*.py, tests/**/*.py | 1s | yes | filled |
| unit | test-file | test-unit | tests/unit/test_*.py | 1s | yes | filled |
| integration | - | test-integration | - | 30s | yes | filled |
| end-to-end | - | test-e2e | - | 10s | yes | filled |
| secrets | - | scan-secrets | - | 1s | yes | filled |
| dependencies | - | scan-deps | - | 1s | no | filled |
| code-security | - | scan-code | - | 3s | no | filled |

## Running a single test

make test-one NAME=<test name>

## What these checks do not cover

- The Swift helper and the real Apple Reminders: GitHub runs on Linux, against a stand-in.
- types reads the Python code only; the page's code is too small for a type checker.
- dependencies asks osv.dev and code-security fetches its rules from the Semgrep registry, so neither blocks. Advisories deferred in `osv-scanner.toml` are not reported.
- secrets reads the git history, not files that were never committed.
- The page is tried in Chromium only.

## Services that must be running

make services-up
