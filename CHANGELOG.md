# Changelog

All notable changes to this project are documented here. The format follows [Keep a Changelog](https://keepachangelog.com/en/1.1.0/), and the project uses [Semantic Versioning](https://semver.org/).

## [Unreleased]

### Planned (Stage 2)
- Onboard the public demo APIs (onboarding summary, service objects, schemas, full suite, published results).

## [1.0.0] - 2026-12-20

Stage 1: the generic framework, proven against an in-repo fake API.

### Added
- **Phase 1, skeleton:** uv project (Python 3.13, locked dependencies), ruff, mypy `--strict`, pre-commit, Makefile, `.editorconfig`, MIT licence, environment config with `${VAR:-default}` interpolation and validation.
- **Phase 2, core:** `HttpClient` (timeouts, correlation IDs, timing, masked logging, report attachments), safe `RetryPolicy` (idempotent-only for 5xx and network errors, 429 with `Retry-After`), secret/PII masking, curl rendering, auth strategies (none, API key, Basic, Bearer with JWT expiry detection, login endpoint, OAuth2 client-credentials/password/refresh, cookie session + CSRF, HMAC, mTLS) with a shared token cache, codecs (JSON, form, XML via defusedxml, text, binary), GraphQL adapter, SOAP/gRPC/stream extension points, `ClientFactory`.
- **Phase 3, fake API:** FastAPI service covering auth, roles, API keys, CRUD with validation, ownership, orders/payments, idempotency, business rules, pagination, 202-then-poll jobs, webhooks, files, GraphQL, transient 503 and 429 endpoints, security headers and one error format.
- **Phase 4, layers and reference suite:** service objects, strict pydantic contracts, JSON schemas, `Workflow`/`ScenarioContext`, `DataContext` (seeded Faker, unique run/worker names), `CleanupRegistry` with an orphan ledger, `expect()`/`soft_assertions()`, `wait_until()`, `WebhookReceiver`. 117 reference tests with traceable IDs and a test plan with a coverage matrix.
- **Phase 5, reporting:** Allure categories (product / test / environment / config / known bugs), environment info, pre-flight health check that stops the run (exit code 3), orphaned-data summary, `tc` and `quarantine(ticket)` markers.
- **Phase 6, delivery:** Dockerfile + compose (non-root), GitHub Actions CI (lint, types, gitleaks, pip-audit, unit + smoke with a 90% coverage gate) and nightly regression publishing the Allure report with history to GitHub Pages.
- **Phase 7, docs:** README, ARCHITECTURE (layers, decisions, scenario playbook), CONTRIBUTING (API onboarding, test templates, PR checklist), this changelog.

- **Executive summary report** for leads and managers: release verdict (READY / AT RISK / NOT READY / BLOCKED) from failure categories, headline numbers, quality by area, needs attention with the reason, known bugs, orphaned data, results per module, slowest tests. HTML (light and dark), Markdown (GitHub job summary) and JSON. Framework self-tests are reported apart from the API results. Published to GitHub Pages at `/summary/`.

### Fixed during development (found by the framework's own tests)
- Non-transient transport errors (e.g. an illegal header value) were being retried. Now only timeouts, network errors and remote protocol errors are retried.
- Multipart request bodies were rendered as "streamed" in curl output. They now show the content length.
