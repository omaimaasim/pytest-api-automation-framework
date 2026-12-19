# Architecture

## Goals that drive the design

1. **Any API, no core rewrite.** A new service is added with config plus new classes. Unusual protocols, auth schemes and formats plug in through registries.
2. **Tests read like business rules.** Tests call service objects (`users.create(...)`), never raw URLs or `httpx`.
3. **Failures explain themselves.** Every assertion message carries the request line and a body preview. Every exchange is attached to the report as a masked curl command plus the response.
4. **Reliable by construction.** Retries only where they are safe, no fixed sleeps, unique data per run and worker, and cleanup that always runs and reports what it could not undo.

## Layers

```mermaid
flowchart TD
  subgraph Tests["tests/"]
    T[Test functions] --> FX[Fixtures - conftest.py]
  end
  subgraph Domain["apis/&lt;service&gt;/"]
    SVC[Service objects]
    MOD[Pydantic models]
    SCH[JSON schemas]
  end
  subgraph Core["src/apiframework/"]
    WF[workflows - ScenarioContext, Workflow]
    AS[assertions - expect, soft_assertions, schema]
    DATA[data - DataContext, CleanupRegistry]
    FAC[core.factory - ClientFactory]
    CL[core.client - HttpClient]
    RT[core.retry - RetryPolicy]
    AUTH[auth - strategies + registry]
    SER[serializers - codecs registry]
    AD[core.adapters - GraphQL, extension points]
    CFG[config - RunSettings, env YAML]
    REP[reporting - attachments, categories, health]
    UT[utils - wait_until, files]
    MK[mocks - WebhookReceiver]
    PL[pytest_plugin]
  end
  T --> SVC
  T --> WF
  T --> AS
  FX --> DATA
  FX --> FAC
  SVC --> CL
  AD --> CL
  FAC --> CL
  FAC --> AUTH
  CL --> RT
  CL --> SER
  CL --> REP
  CFG --> FAC
  PL --> CFG
  PL --> FAC
  PL --> DATA
  PL --> REP
```

| Layer | Module | Responsibility |
|---|---|---|
| Config | `config/settings.py` | `RunSettings` (env vars, `.env`) plus `config/environments/<env>.yaml` per environment. `${VAR}` / `${VAR:-default}` keeps secrets out of files. Validated by pydantic, and errors name the missing variable. |
| HTTP core | `core/client.py` | The only place requests are sent: base URL, headers, timeout on every request, correlation ID, retry loop, timing, masked logging, report attachments. Body options: `json=`, `body=` + `content_type=`, raw `content=`, `files=`. |
| Retry | `core/retry.py` | 502/503/504 and network errors are retried for idempotent methods only. 429 is retried for any method after `Retry-After`, with a cap. Exponential backoff. Invalid requests (e.g. `LocalProtocolError`) are never retried. |
| Auth | `auth/strategies.py`, `auth/factory.py` | `httpx.Auth` flows chosen by `auth.type`: none, api_key, basic, bearer (with expiry detection), token_endpoint, oauth2 (client credentials / password / refresh), cookie_session (+CSRF), hmac. mTLS through `client_cert`. Tokens are cached per identity and refreshed once on 401. `register_auth()` adds new schemes. |
| Serializers | `serializers/codecs.py` | JSON (+ `*+json`), form, XML (built with ElementTree, parsed with defusedxml), text, binary. `register_codec()` adds formats. |
| Protocol adapters | `core/adapters/` | REST (HttpClient), GraphQL (`GraphQLClient`, splits `data`/`errors`). SOAP, gRPC and WebSocket/SSE are typed interfaces that fail loudly until implemented. |
| Service objects | `apis/<service>/services` | Business methods per resource on top of `BaseService`. |
| Models | `apis/<service>/models` | Request builders and strict response contracts (`extra="forbid"` catches unplanned data exposure). |
| Workflows | `workflows/context.py` | `Workflow` runs named steps, each its own Allure step. `ScenarioContext` passes IDs and tokens between steps. A failure names the exact step. |
| Test data | `data/` | Seeded Faker (`FAKER_SEED` reproduces a run), unique `autotest_<run>_<worker>_…` names, JSON/YAML/CSV loaders, `CleanupRegistry` (reverse order, always runs, orphans reported). |
| Assertions | `assertions/expect.py` | Fluent `expect(resp)` checks, JSON Schema 2020-12 validation listing every violation, pydantic model parsing, `soft_assertions()`. |
| Utilities | `utils/`, `mocks/` | `wait_until` (polling with timeout, growing interval; the only allowed wait), file helpers, local `WebhookReceiver`. |
| Reporting | `reporting/` | Allure attachments (masked), failure categories, environment info, pre-flight health check, and the executive summary (`summary.py`: verdict, per-area quality, needs attention; HTML/Markdown/JSON). |
| pytest plugin | `pytest_plugin.py` | Options (`--env`, `--faker-seed`), shared seed/run id across xdist workers, fixtures (`clients`, `data`, `cleanup`, `environment`), `tc`/`quarantine` markers, orphan summary. |

## Key decisions and trade-offs

| Decision | Why | Trade-off |
|---|---|---|
| **httpx** over requests | One client for sync and async, HTTP/2, first-class `Auth` flows for token refresh, and `MockTransport` for fast unit tests without a mocking library. | Slightly less familiar to some testers than requests. |
| **Service objects** instead of raw calls in tests | API changes are fixed in one place, and tests stay readable. | One more layer to maintain per API. |
| **Two contract checks**: JSON Schema and pydantic | Schemas are language-neutral and shareable with developers. Models give typed objects to the test code. | Two artifacts per resource. For APIs with OpenAPI, schemas are generated from the spec. |
| **Retry only safe requests** | A retried POST could create a duplicate order or payment and hide a real bug. | Some flakiness on non-idempotent calls stays visible. That is intended, so it gets fixed at the source. |
| **Health check stops the run** (exit code 3) | One clear "environment unavailable" message instead of hundreds of misleading red tests. | A partially working service stops everything. Use `--skip-health-check` to override. |
| **Fake API in the repo** | Proves the framework in CI with no external dependency, and demonstrates every scenario. | It is test infrastructure that needs maintaining. |
| **Plugin loaded from `tests/conftest.py`** rather than a `pytest11` entry point | Coverage starts before the framework is imported, so coverage numbers are accurate. | Another project reusing the package adds one line to its conftest. |

## Failure categories (Allure)

| Category | Meaning | Typical cause |
|---|---|---|
| Product defects | an assertion failed | the API behaves differently from the requirement |
| Test defects | test code raised an unexpected error | a bug in a test or service object |
| Environment issues | network or service unavailable | the environment is down |
| Test configuration / credentials | `ConfigError`, `AuthError`, `TokenExpiredError` | a missing env var or an expired token |
| Known product bugs | `xfail(strict=True, reason="BUG: …")` | a documented open bug. Strict mode turns it red once the bug is fixed, so the marker gets removed |

## Scenario playbook

How each scenario from the requirements is handled. "Example" points at a working test. Everything else is a documented approach, to be implemented when a real API needs it.

| # | Scenario | Approach | Example |
|---|---|---|---|
| 1 | Single API | Service object + `expect()` | `tests/fake_api/test_users_crud.py` |
| 2 | Chained APIs in one service | `Workflow` + `ScenarioContext`, cleanup in reverse order | `test_orders_workflow.py::test_checkout_workflow_user_order_payment` |
| 3 | Cross-service workflows | Same `Workflow`, with service objects from different services (`clients.rest("payments")`, `clients.rest("users")`). Each service has its own config, auth and health check. | Same pattern as #2 (one service in the fake) |
| 4 | Third-party dependency we can't call | Point that service's `base_url` at a stub: `WebhookReceiver`-style local server, WireMock container, or `httpx.MockTransport`. The stub returns realistic success **and** failure responses (timeouts, 500s, declines). | `WebhookReceiver` in `test_async_and_files.py`; `MockTransport` in `tests/unit` |
| 5 | Async: 202 + poll, webhooks, queues | `wait_until()` for polling, `WebhookReceiver` for callbacks. For queues, add a consumer that implements a `receive(timeout_s)` method and use `wait_until` on it. | `ASYNC-001`, `ASYNC-002` |
| 6 | Region / locale rules | Data-driven `parametrize` over locales and per-country data files (currency, decimals, time zones, IBAN/phone formats). Send `Accept-Language` through per-request headers. | `I18N-001`, `BR-ORD-02` |
| 7 | Multi-tenant, roles | One role entry per tenant/role in the env YAML. Tenant headers go in `headers:`. Parametrize the same test over roles and assert isolation (as in `AUTH-009/010`). | `AUTH-009..013` |
| 8 | Feature flags / API versions | One service entry per version (`users_v1`, `users_v2`) or a version header in config. Parametrize tests over the service names. | config only |
| 9 | Large data and files | Pagination helpers in the service object (page/offset or cursor), `files=` multipart, `make_payload()` + `sha256()` for content checks. | `USR-007`, `FILE-001` |
| 10 | Unstable environments | Pre-flight health check, timeouts, safe retries, failure categories | `RES-001..003`, plugin tests |
| 11 | Multiple environments | `ENV=<name>` (or `--env`) selects `config/environments/<name>.yaml`. No code changes. | `local.yaml`, `demo.yaml.example` |

## Extension points

| To add… | Do this |
|---|---|
| A new API/service | Follow [CONTRIBUTING.md](../CONTRIBUTING.md#onboard-a-new-api). |
| A new auth scheme | Write an `httpx.Auth` subclass, then `register_auth("my_scheme", builder)` in a conftest. Use `auth.type: my_scheme` in YAML. |
| A new body format | `register_codec("application/x-foo", encoder, decoder)`. |
| A new protocol | Implement the interface in `core/adapters/extensions.py`, add the client library to `pyproject.toml`, expose it from `ClientFactory`. |
| A new data source | Add a loader next to `load_data()` (for example a read-only DB query), and keep it behind config. |
