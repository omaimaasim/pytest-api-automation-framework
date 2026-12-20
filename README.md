# API Automation Framework · Python + pytest

[![CI](https://github.com/omaimaasim/pytest-api-automation-framework/actions/workflows/ci.yml/badge.svg)](https://github.com/omaimaasim/pytest-api-automation-framework/actions/workflows/ci.yml)
[![Regression](https://github.com/omaimaasim/pytest-api-automation-framework/actions/workflows/regression.yml/badge.svg)](https://github.com/omaimaasim/pytest-api-automation-framework/actions/workflows/regression.yml)
[![Executive summary](https://img.shields.io/badge/executive%20summary-live-2ea44f)](https://omaimaasim.github.io/pytest-api-automation-framework/summary/)
[![Allure report](https://img.shields.io/badge/Allure-live%20report-orange)](https://omaimaasim.github.io/pytest-api-automation-framework/)
[![Bugs found](https://img.shields.io/badge/DummyJSON%20bugs%20found-8-red)](#known-product-bugs)
![Python](https://img.shields.io/badge/python-3.13-blue)
![Coverage](https://img.shields.io/badge/framework%20coverage-%E2%89%A590%25-brightgreen)
[![License: MIT](https://img.shields.io/badge/license-MIT-lightgrey)](LICENSE)

A production-grade, protocol-agnostic API test automation framework. It tests single endpoints in depth and runs **chained business workflows** across services, with enough coverage at the API layer that business rules do not need UI tests.

| 📊 Live reports (updated by CI on every push to `main` and nightly) | |
|---|---|
| **[Executive summary: DummyJSON](https://omaimaasim.github.io/pytest-api-automation-framework/summary/)** | one page for leads and managers: release verdict, quality by area, known bugs |
| **[Executive summary: reference suite](https://omaimaasim.github.io/pytest-api-automation-framework/summary/fake-api/)** | the same view for the framework's in-repo fake API |
| **[Allure report](https://omaimaasim.github.io/pytest-api-automation-framework/)** | for engineers: every test, step, request (as curl) and response, with trends |

<p align="center">
  <img src="docs/images/executive-summary.png" alt="Live executive summary for the DummyJSON suite: READY verdict, 65 of 65 passed, 9 known-bug tests, quality by area" width="820">
</p>

**Contents:** [What it shows](#what-this-project-demonstrates) · [Highlights](#highlights) · [Results](#results-at-a-glance) · [Bugs found](#known-product-bugs) · [How a test looks](#how-a-test-looks) · [Architecture](#architecture) · [Quick start](#quick-start) · [Running tests](#running-tests) · [Reports](#reports) · [CI/CD](#cicd) · [Adding a new API](#adding-a-new-api)

## What this project demonstrates

- **Test design:** equivalence partitioning, boundary values, decision tables, state transitions and error guessing, each traced to a test-case ID ([test plan](docs/TEST_PLAN_FAKE_API.md)).
- **API depth beyond the happy path:** auth and roles, IDOR/BOLA, privilege escalation, contract drift, idempotency, async jobs, webhooks, rate limits, security headers.
- **Framework engineering:** layered design, strict typing, 95% coverage of the framework's own code, safe retries, secret masking, reproducible data.
- **Delivery:** Docker, GitHub Actions quality gates, nightly regression, reports published for every audience.

## Highlights

- **Any API, no core rewrite:** a new service needs config and a few classes. Pluggable auth (API key, Basic, Bearer/JWT with expiry detection, login endpoint, OAuth2, cookie + CSRF, HMAC signing, mTLS), formats (JSON, XML, form, multipart, binary) and protocols (REST, GraphQL; SOAP/gRPC/WebSocket extension points).
- **Chaining:** `Workflow` + `ScenarioContext` pass data from one call to the next. Every step is validated and reported separately.
- **Safe by design:** retries only for idempotent requests (and 429 with `Retry-After`), a timeout on every request, a pre-flight health check, secrets masked in logs and reports.
- **Reliable data:** seeded Faker (one variable reproduces a run), unique per-run/per-worker names, cleanup that always runs and reports leftovers.
- **Readable failures:** fluent `expect(resp)` assertions that include the request and body in the message, JSON Schema checks listing every violation, strict pydantic contracts.
- **Reports for every audience:** a one-page **executive summary** with a release verdict (READY / AT RISK / NOT READY / BLOCKED), quality per area, what needs attention and why, and known bugs; **Allure** with masked curl + response for every call, failure categories and trends; plus pytest-html, JUnit and a GitHub job summary.
- **Quality gates:** ruff, mypy `--strict`, 90%+ coverage of the framework core, gitleaks, pip-audit, parallel runs with pytest-xdist.

## Results at a glance

| Suite | Tests | Result |
|---|---|---|
| **DummyJSON Products + Auth API** (public, `ENV=dummyjson`) | 74 | ✅ 65 passing · 🐞 **8 product bugs found** (9 strict `xfail` tests) |
| Reference suite against the in-repo fake API | 117 | ✅ all passing, stable across repeated runs |
| Framework unit tests (no network) | 139 | ✅ all passing |
| Framework core coverage | — | 95% (gate: 90%) |

**Stage 2, DummyJSON:** endpoints, input sources, dependency graph and the owner's decisions are in the [onboarding summary](docs/ONBOARDING_DUMMYJSON_PRODUCTS.md); scenarios and the coverage matrix are in the [test plan](docs/TEST_PLAN_DUMMYJSON.md). Every list, search, sort and filter result is checked against the full catalogue, not only for status 200, and business rules are checked over all 194 products.

The reference suite covers positive, negative and boundary values, auth (401/403, token expiry, logout, API keys), IDOR/BOLA, privilege escalation, contract, business rules, chained workflows, idempotency, 202-then-poll, webhooks, file upload/download, GraphQL, retries/429, security headers, injection strings, i18n and response-time SLAs. See the [test plan and coverage matrix](docs/TEST_PLAN_FAKE_API.md).

## How a test looks

A single-API test reads like the requirement (from [`test_users_crud.py`](tests/fake_api/test_users_crud.py)):

```python
@pytest.mark.tc("USR-001")
def test_create_user_returns_201_with_location_and_persists(users_api, new_user, cleanup) -> None:
    payload = new_user(age=30)

    response = users_api.create(payload)

    expect(response).status(201).schema("user.json")
    user = expect(response).model(User)
    cleanup.add(f"user {user.id}", lambda: users_api.delete(user.id))
    expect(response).header("Location", equals=f"/users/{user.id}")
    # Read it back: the data is really stored, not just echoed.
    expect(users_api.get(user.id)).status(200).json_path("email", equals=payload.email)
```

A chained workflow passes data from step to step, and a failure names the exact step (from [`test_orders_workflow.py`](tests/fake_api/test_orders_workflow.py)):

```python
(
    Workflow("checkout")
    .step("create user", create_user)
    .step("create order for that user", create_order)
    .step("verify the calculated total", verify_total)
    .step("pay the order", pay)
    .step("order status becomes paid", verify_paid)
    .run()
)
```

When an assertion fails, the message carries the request and the response body, and the Allure report has the masked curl command to replay it.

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
apis/<service>/       per-API service objects, models and JSON schemas (fake_api, dummyjson)
tests/unit/           tests of the framework itself
tests/fake_api/       reference suite + the local fake API it runs against
tests/dummyjson/      Stage 2 suite for the public DummyJSON API
config/environments/  one YAML per environment
docs/                 architecture, test plans, images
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
| DummyJSON suite (public API) | `ENV=dummyjson uv run pytest -m dummyjson -n 2` (no setup: the demo login is looked up in DummyJSON's own users API) |
| Another environment | `ENV=<name> make test` or `uv run pytest --env <name>` (each suite runs only where its service is configured) |
| Reproduce a run's data | `FAKER_SEED=<seed shown in the run header> make test` |
| In Docker, like CI | `make docker-test` |
| Lint / types | `make lint typecheck` |

Markers: `smoke`, `regression`, `negative`, `auth`, `security`, `contract`, `workflow`, `async_flow`, `performance`, `unit`, `fake_api`, `tc(id)`, `quarantine(ticket)`.

## Reports

| Report | Where |
|---|---|
| **Executive summary**: verdict, pass rate, quality by area, needs attention, known bugs, slowest tests | `reports/executive-summary.html` after every run (also `summary.md`, `summary.json`); shown on every CI run's summary page; live: [DummyJSON](https://omaimaasim.github.io/pytest-api-automation-framework/summary/) · [reference suite](https://omaimaasim.github.io/pytest-api-automation-framework/summary/fake-api/) · [JSON](https://omaimaasim.github.io/pytest-api-automation-framework/summary/summary.json) |
| Allure (steps, masked curl + response per call, categories, trends) | `make report && make serve-report` locally; [live on GitHub Pages](https://omaimaasim.github.io/pytest-api-automation-framework/) |
| Single-file HTML | `reports/report.html` |
| JUnit XML | `reports/junit.xml` |
| Coverage | terminal + `coverage.xml` |

Failures are grouped into **Product defects** (assertion failed), **Test defects** (test code error), **Environment issues** (service down/network), **Test configuration / credentials** and **Known product bugs** (strict `xfail`). If a service is down, the run stops at the start with `ENVIRONMENT UNAVAILABLE` instead of producing hundreds of red tests.

## CI/CD

| Workflow | When | What |
|---|---|---|
| `CI` | every push and PR | ruff + mypy · gitleaks + pip-audit · unit tests (coverage ≥ 90%) + smoke (fake API and DummyJSON) · on `main`: full regression and report publishing |
| `Regression` | nightly 02:00 UTC and on demand | fake API suite + DummyJSON suite; publishes the [Allure report](https://omaimaasim.github.io/pytest-api-automation-framework/) with history and both executive summaries ([DummyJSON](https://omaimaasim.github.io/pytest-api-automation-framework/summary/), [reference suite](https://omaimaasim.github.io/pytest-api-automation-framework/summary/fake-api/)) to GitHub Pages |

Secrets come only from GitHub Secrets. Reports are never committed to `main`; they live on the `gh-pages` branch and as build artifacts.

## Adding a new API

Follow [CONTRIBUTING.md](CONTRIBUTING.md#onboard-a-new-api). In short: an onboarding summary (endpoints, where each input comes from, dependency graph, auth, business rules, safe environment), then config → models/schemas → service objects → fixtures → tests → test plan.

## Known product bugs

Found in DummyJSON during Stage 2. Each one is a strict `xfail` test in [`tests/dummyjson/test_known_bugs.py`](tests/dummyjson/test_known_bugs.py): if DummyJSON fixes it, the test passes, strict mode turns the run red, and the bug is closed here.

| ID | Severity | Bug | Expected |
|---|---|---|---|
| DJ-001 | Major | `POST /products/add` accepts an empty product (201) | 400, title required |
| DJ-002 | Major | `POST /products/add` accepts a text price (201) | 400, price must be a number |
| DJ-003 | Major | `PATCH /products/{id}` accepts a negative price (200) | 400, price must be > 0 |
| DJ-008 | Major | `PUT`/`PATCH /products/{id}` return a partial product: 11 fields missing (sku, reviews, meta, dimensions, …) | the full product, as documented |
| DJ-007 | Minor | Same stock level, different `availabilityStatus`: stock 7 is "In Stock" for products 58, 88, 136 but "Low Stock" for 15, 64, 189 | one consistent threshold |
| DJ-004 | Minor | Wrong password returns 400 | 401 Unauthorized |
| DJ-005 | Minor | Unknown category returns 200 with an empty list | 404 Not Found |
| DJ-006 | Minor | Unknown `sortBy` field is silently ignored | 400 naming the field |

## Troubleshooting

- **`ModuleNotFoundError: apiframework` in a child process on macOS:** files inside `.venv` can get the macOS "hidden" flag, and Python 3.13 then skips the editable-install `.pth` file. `pytest` itself is unaffected (it uses `pythonpath` from `pyproject.toml`). For other tools run `chflags -R nohidden .venv`.
- **`pytest: error: unrecognized arguments: --summary-dir`:** write `--summary-dir=path` (with `=`). With a space, pytest reads an existing folder as a test path before the framework's options are loaded.
- **`ConfigError: Environment variable 'X' is required`:** add `X` to `.env` (see `.env.example`).
- **`TokenExpiredError`:** generate a new token and update `.env` or the GitHub secret.

## Licence

[MIT](LICENSE)
