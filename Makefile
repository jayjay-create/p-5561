.PHONY: check

check:
	@plan=$$(tr -d '\r' < docs/agents/checks.md | awk -F'|' 'NF >= 8 { if (!seen++) next; for (i = 2; i <= 8; i++) gsub(/^[ \t`]+|[ \t`]+$$/, "", $$i); if ($$2 ~ /^[-:]+$$/) next; if ($$8 !~ /^(filled$$|skipped \((state|user)\):)/) print "empty", $$2; else if ($$7 == "yes" && $$8 == "filled" && $$4 != "-" && $$4 != "") print "run", $$4; else print "off", $$2 }'); \
	if [ -z "$$plan" ]; then echo "check: docs/agents/checks.md holds no row of the check table"; exit 1; fi; \
	undecided=$$(printf '%s\n' "$$plan" | awk '$$1 == "empty" { printf "%s ", $$2 }'); \
	if [ -n "$$undecided" ]; then \
	  files=$$(git ls-files --cached --others --exclude-standard) || files=unreadable; \
	  if printf '%s\n' "$$files" | grep -v -E '\.md$$|^LICENSE[^/]*$$|^\.gitignore$$|^\.gitattributes$$|^\.editorconfig$$|^\.claude/|^\.github/workflows/checks\.yml$$|^(GNUm|[Mm])akefile$$' | grep -q .; then \
	    echo "check: this project holds code, and these check classes are not decided yet: $$undecided"; \
	    echo "check: run /devloop:setup-checks on this branch, which decides them"; \
	    exit 1; \
	  fi; \
	  echo "check: nothing to check yet, this project holds no code"; \
	  exit 0; \
	fi; \
	red=; \
	for target in $$(printf '%s\n' "$$plan" | awk '$$1 == "run" { print $$2 }'); do \
	  $(MAKE) "$$target" || red="$$red $$target"; \
	done; \
	if [ -n "$$red" ]; then echo "check: red:$$red"; exit 1; fi

BIOME := npx --no-install biome

.PHONY: fmt fmt-file lint lint-file types test-file test-unit test-integration test-e2e
.PHONY: scan-secrets scan-deps scan-code

fmt:
	uv run ruff format --check .
	$(BIOME) format .

fmt-file:
	@test -n "$(FILE)" || { echo "fmt-file: FILE is missing"; exit 1; }
	case "$(FILE)" in *.py) uv run ruff format --check "$(FILE)" ;; *) $(BIOME) format "$(FILE)" ;; esac

lint:
	uv run ruff check .
	$(BIOME) lint --error-on-warnings .

lint-file:
	@test -n "$(FILE)" || { echo "lint-file: FILE is missing"; exit 1; }
	case "$(FILE)" in *.py) uv run ruff check "$(FILE)" ;; *) $(BIOME) lint --error-on-warnings "$(FILE)" ;; esac

types:
	uv run mypy

test-file:
	@test -n "$(FILE)" || { echo "test-file: FILE is missing"; exit 1; }
	uv run pytest "$(FILE)"

test-unit:
	uv run pytest tests/unit

test-integration:
	uv run pytest tests/integration

test-e2e:
	uv run pytest tests/e2e

scan-secrets:
	gitleaks git --no-banner --redact .

scan-deps:
	osv-scanner scan source -r .

scan-code:
	uv run semgrep scan --config p/default --metrics=off --error haushalt

.PHONY: test-one

test-one:
	@test -n "$(NAME)" || { echo "test-one: NAME is missing"; exit 1; }
	uv run pytest -k "$(NAME)"

.PHONY: fmt-write

fmt-write:
	uv run ruff format .
	$(BIOME) check --write .

.PHONY: services-up

services-up:
	@echo "services-up: no service has to run"
