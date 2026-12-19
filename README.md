# API Automation Framework · Python + pytest

[![CI](https://github.com/omaimaasim/pytest-api-automation-framework/actions/workflows/ci.yml/badge.svg)](https://github.com/omaimaasim/pytest-api-automation-framework/actions/workflows/ci.yml)
[![Regression](https://github.com/omaimaasim/pytest-api-automation-framework/actions/workflows/regression.yml/badge.svg)](https://github.com/omaimaasim/pytest-api-automation-framework/actions/workflows/regression.yml)
[![Allure report](https://img.shields.io/badge/Allure-live%20report-orange)](https://omaimaasim.github.io/pytest-api-automation-framework/)
![Python](https://img.shields.io/badge/python-3.13-blue)
![Coverage](https://img.shields.io/badge/framework%20coverage-%E2%89%A590%25-brightgreen)
[![License: MIT](https://img.shields.io/badge/license-MIT-lightgrey)](LICENSE)

A production-grade, protocol-agnostic API test automation framework. It tests single endpoints in depth and runs **chained business workflows** across services, with enough coverage at the API layer that business rules do not need UI tests.

**📊 Live reports** (published by CI after every run on `main` and every night):
- **Executive summary** (one page for leads and managers): https://omaimaasim.github.io/pytest-api-automation-framework/summary/
- **Allure report** (every test, step, request and response): https://omaimaasim.github.io/pytest-api-automation-framework/

## Highlights

- **Any API, no core rewrite:** a new service needs config and a few classes. Pluggable auth (API key, Basic, Bearer/JWT with expiry detection, login endpoint, OAuth2, cookie + CSRF, HMAC signing, mTLS), formats (JSON, XML, form, multipart, binary) and protocols (REST, GraphQL; SOAP/gRPC/WebSocket extension points).
- **Chaining:** `Workflow` + `ScenarioContext` pass data from one call to the next. Every step is validated and reported separately.
- **Safe by design:** retries only for idempotent requests (and 429 with `Retry-After`), a timeout on every request, a pre-flight health check, secrets masked in logs and reports.
- **Reliable data:** seeded Faker (one variable reproduces a run), unique per-run/per-worker names, cleanup that always runs and reports leftovers.
- **Readable failures:** fluent `expect(resp)` assertions that include the request and body in the message, JSON Schema checks listing every violation, strict pydantic contracts.
- **Reports for every audience:** a one-page **executive summary** with a release verdict (READY / AT RISK / NOT READY / BLOCKED), quality per area, what needs attention and why, and known bugs; **Allure** with masked curl + response for every call, failure categories and trends; plus pytest-html, JUnit and a GitHub job summary.
- **Quality gates:** ruff, mypy `--strict`, 90%+ coverage of the framework core, gitleaks, pip-audit, parallel runs with pytest-xdist.

## Results at a glance (Stage 1)

| Suite | Tests | Result |
|---|---|---|
| Framework unit tests (no network) | 122 | ✅ all passing |
| Reference suite against the in-repo fake API | 117 | ✅ all passing, stable across repeated runs |
| Framework core coverage | — | 97% (gate: 90%) |
| Known product bugs (`xfail`) | 0 | — |

The reference suite covers positive, negative and boundary values, auth (401/403, token expiry, logout, API keys), IDOR/BOLA, privilege escalation, contract, business rules, chained workflows, idempotency, 202-then-poll, webhooks, file upload/download, GraphQL, retries/429, security headers, injection strings, i18n and response-time SLAs. See the [test plan and coverage matrix](docs/TEST_PLAN_FAKE_API.md).

> **Stage 2** (in progress): onboarding public demo APIs with the [onboarding process](CONTRIBUTING.md#onboard-a-new-api). Their results will appear here and in the live report.

## Architecture

```mermaid
flowchart LR
  T[Tests] --> W[Workflows<br/>chaining]
  T --> S[Service objects]
  W --> S
  S --> C[HttpClient<br/>timeouts · retries · masking]
  C --> A[Auth strategies]
  C --> F[Serializers]
  T --> X[expect / schema / models]
  T --> D[Test data + cleanup]
  CFG[Env config YAML + .env] --> C
  C -.-> R[Allure · HTML · JUnit]
```

Details, decisions and the playbook for each scenario (cross-service, third-party mocks, async, locales, multi-tenant, versions…): [docs/ARCHITECTURE.md](docs/ARCHITECTURE.md).

## Project layout

```
src/apiframework/     generic framework (config, core, auth, serializers, assertions, data, workflows, reporting)
apis/<service>/       per-API service objects, models and JSON schemas
tests/unit/           tests of the framework itself
tests/fake_api/       reference suite + the local fake API it runs against
config/environments/  one YAML per environment
docs/                 architecture, test plans
docker/               Dockerfile + compose (same run as CI)
.github/workflows/    CI (push/PR) and nightly regression + report publishing
```

## Quick start

Requirements: [uv](https://docs.astral.sh/uv/) (installs Python 3.13 for you). Optional: Docker, Allure CLI.

```bash
git clone https://github.com/omaimaasim/pytest-api-automation-framework.git
cd pytest-api-automation-framework
uv sync
cp .env.example .env
make test
```

## Running tests

| Goal | Command |
|---|---|
| Everything, in parallel, with coverage | `make test` |
| Smoke only | `make smoke` |
| Full regression (quarantine excluded, coverage gate) | `make regression` |
| Framework unit tests only | `make unit` |
| Filter by marker | `make test MARKERS="auth and not slow"` or `uv run pytest -m "workflow"` |
| Another environment | `ENV=demo make test` or `uv run pytest --env demo` |
| Reproduce a run's data | `FAKER_SEED=<seed shown in the run header> make test` |
| In Docker, like CI | `make docker-test` |
| Lint / types | `make lint typecheck` |

Markers: `smoke`, `regression`, `negative`, `auth`, `security`, `contract`, `workflow`, `async_flow`, `performance`, `unit`, `fake_api`, `tc(id)`, `quarantine(ticket)`.

## Reports

| Report | Where |
|---|---|
| **Executive summary**: verdict, pass rate, quality by area, needs attention, known bugs, slowest tests | `reports/executive-summary.html` after every run (also `summary.md`, `summary.json`); live at `/summary/` on GitHub Pages; shown on every CI run's summary page |
| Allure (steps, masked curl + response per call, categories, trends) | `make report && make serve-report` locally; live on GitHub Pages from CI |
| Single-file HTML | `reports/report.html` |
| JUnit XML | `reports/junit.xml` |
| Coverage | terminal + `coverage.xml` |

Failures are grouped into **Product defects** (assertion failed), **Test defects** (test code error), **Environment issues** (service down/network), **Test configuration / credentials** and **Known product bugs** (strict `xfail`). If a service is down, the run stops at the start with `ENVIRONMENT UNAVAILABLE` instead of producing hundreds of red tests.

## CI/CD

| Workflow | When | What |
|---|---|---|
| `CI` | every push and PR | ruff + mypy · gitleaks + pip-audit · unit tests (coverage ≥ 90%) + smoke · on `main`: full regression and report publishing |
| `Regression` | nightly 02:00 UTC and on demand | full suite, Allure report with history to GitHub Pages |

Secrets come only from GitHub Secrets. Reports are never committed to `main`; they live on the `gh-pages` branch and as build artifacts.

## Adding a new API

Follow [CONTRIBUTING.md](CONTRIBUTING.md#onboard-a-new-api). In short: an onboarding summary (endpoints, where each input comes from, dependency graph, auth, business rules, safe environment), then config → models/schemas → service objects → fixtures → tests → test plan.

## Known product bugs

None found yet. Each bug found in a tested API is listed here with its strict `xfail` test and ticket.

## Troubleshooting

- **`ModuleNotFoundError: apiframework` in a child process on macOS:** files inside `.venv` can get the macOS "hidden" flag, and Python 3.13 then skips the editable-install `.pth` file. `pytest` itself is unaffected (it uses `pythonpath` from `pyproject.toml`). For other tools run `chflags -R nohidden .venv`.
- **`ConfigError: Environment variable 'X' is required`:** add `X` to `.env` (see `.env.example`).
- **`TokenExpiredError`:** generate a new token and update `.env` or the GitHub secret.

## Licence

[MIT](LICENSE)
