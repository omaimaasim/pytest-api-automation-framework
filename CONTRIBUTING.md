# Contributing

Everything you need to extend the framework without asking anyone. If something here is unclear, that is a documentation bug: fix it in the same PR.

## Setup

```bash
uv sync            # installs the pinned dependencies from uv.lock
uv run pre-commit install
cp .env.example .env
make test          # full suite against the local fake API
```

## Onboard a new API

Do this every time a new API arrives, **before writing tests**.

1. **Read what you were given** (OpenAPI/Swagger, Postman collection, docs, a URL). List every endpoint, method, request field and response field.
2. **Map where every input comes from**: generated data (Faker), another API's response, data that must already exist (seeded test accounts), or a value only the owner can give (credentials, tokens, OTP).
3. **Draw the dependency graph** (mermaid) of which call must happen before which. This decides the setup steps and the workflows.
4. **Missing dependency?** Stop and ask for that API, its docs or valid sample values. If it cannot be provided, agree on one of these: a stub/mock, seeded data, or leaving those tests out with the reason documented. Never invent values that only look valid.
5. **Auth:** find out how a token is obtained, its lifetime, the roles that exist, and whether MFA/OTP applies. Secrets go only in `.env` (local) and GitHub Secrets (CI). Never in chat, code, logs or commits.
6. **Business rules** an API file cannot show: limits, state transitions, fees, idempotency, approvals.
7. **Safe environment:** sandbox/test only for sensitive domains. Can tests create and delete data? Is there a reset?
8. **Write the onboarding summary** (endpoints, input sources, dependency graph, open questions) and get it confirmed.

Then build it through the normal layers:

```
config/environments/<env>.yaml     → service entry: base_url, auth, roles, SLA, health_path
apis/<service>/models/__init__.py  → request builders + strict response models
apis/<service>/schemas/*.json      → JSON schemas (generated from OpenAPI when available)
apis/<service>/services/__init__.py→ one BaseService subclass per resource
tests/<service>/conftest.py        → service fixtures per role + data builders with cleanup
tests/<service>/test_*.py          → tests
docs/TEST_PLAN_<SERVICE>.md        → scenario list with IDs + coverage matrix
```

### 1. Config

```yaml
# config/environments/demo.yaml
services:
  bank:
    base_url: "${BANK_BASE_URL}"
    health_path: /health
    response_time_sla_ms: 2000
    auth:
      type: oauth2_client_credentials
      token_url: /oauth/token
      client_id: "${BANK_CLIENT_ID}"
      client_secret: "${BANK_CLIENT_SECRET}"
    roles:
      teller: {type: token_endpoint, token_url: /login, username: "${BANK_TELLER}", password: "${BANK_TELLER_PASSWORD}"}
```

Add every new variable to `.env.example` (with a fake value), and to GitHub Secrets for CI.

Mark the suite with the service it needs, in `tests/<service>/conftest.py`, so it only runs where that service is configured:

```python
def pytest_collection_modifyitems(items):
    for item in items:
        if "tests/bank/" in item.nodeid:
            item.add_marker(pytest.mark.requires_service("bank"))
```

For shared or public APIs, add `min_interval_s` to the service config to stay well below their rate limit.

### 2. Service object

```python
class AccountsApi(BaseService):
    resource = "/accounts"

    def open(self, customer_id: int, currency: str) -> ApiResponse:
        payload = {"customer_id": customer_id, "currency": currency}
        return self.client.post(self.path(), json=payload)

    def get(self, account_id: str) -> ApiResponse:
        return self.client.get(self.path(account_id))
```

### 3. Fixtures with cleanup

```python
@pytest.fixture(scope="session")
def accounts_api(clients):
    return AccountsApi(clients.rest("bank", "teller"))


@pytest.fixture
def open_account(accounts_api, cleanup):
    def _open(**overrides):
        resp = accounts_api.open(**{"customer_id": 1, "currency": "USD", **overrides})
        assert resp.status_code == 201, resp.text
        account = resp.json()
        cleanup.add(f"account {account['id']}", lambda: accounts_api.close(account["id"]))
        return account

    return _open
```

## Write a single-API test

```python
@pytest.mark.regression
@pytest.mark.tc("ACC-001")
def test_open_account_returns_201_and_zero_balance(accounts_api, open_account) -> None:
    account = open_account(currency="EUR")  # Arrange + Act

    response = accounts_api.get(account["id"])  # Assert
    expect(response).status(200).schema("account.json").json_path("balance", equals="0.00")
```

Rules:

- **Arrange–Act–Assert**, one behaviour per test. The name says the behaviour and the expected result: `test_<action>_<returns/does>_<what>_when_<condition>`.
- **No raw URLs in tests.** Go through service objects. (Negative tests that need malformed input may use `api.client.post(..., content=b"...")`.)
- **No `time.sleep`.** Use `wait_until()`.
- **Unique data only**: `data.unique(...)`, `data.unique_email()`. Never hard-code IDs that other runs could also use.
- **Everything you create gets a `cleanup.add(...)`.**
- **Product bug found?** Do not change the assertion to make it pass. Use `@pytest.mark.xfail(strict=True, reason="BUG: JIRA-123 short description")` and add the bug to the README.

## Write a workflow (chained) test

```python
def test_transfer_between_accounts(accounts_api, transfers_api, open_account) -> None:
    def open_both(ctx):
        ctx.set("from", open_account(balance="100.00")["id"])
        ctx.set("to", open_account()["id"])

    def transfer(ctx):
        resp = transfers_api.send(ctx.require("from"), ctx.require("to"), "25.00")
        expect(resp).status(201)
        ctx.set("transfer_id", resp.json()["id"])

    def balances_updated(ctx):
        expect(accounts_api.get(ctx.require("from"))).json_path("balance", equals="75.00")

    (
        Workflow("transfer")
        .step("open accounts", open_both)
        .step("transfer", transfer)
        .step("balances updated", balances_updated)
        .run()
    )
```

Every step validates its own result, so a failure names the exact step.

## Test data

- Small, static edge cases: `tests/<service>/data/*.yaml|json|csv`, loaded with `load_data()` and used in `parametrize` (see `invalid_users.yaml`).
- Dynamic data: `data.faker` (seeded) and `data.faker_for("de_DE")` for locale-specific data.
- Reproduce a failure with the same data: `FAKER_SEED=<seed from the report header> make test`.

## Markers

| Marker | Use for |
|---|---|
| `smoke` | a handful of critical-path checks; runs on every push (target: under 5 minutes) |
| `regression` | everything in the regression suite (nightly) |
| `negative`, `auth`, `security`, `contract`, `workflow`, `async_flow`, `performance` | test type, for filtering and reports |
| `tc("ID")` | traceable test-case ID from the test plan (required for new tests) |
| `quarantine("TICKET-1")` | known-flaky test. **Must** have a ticket. Excluded from CI gates until fixed. |

Unknown markers fail the run (`--strict-markers`). Register new ones in `pyproject.toml`.

## Before you open a PR

- [ ] `make lint typecheck test` passes locally
- [ ] New tests have a `tc` ID, and the test plan / coverage matrix is updated
- [ ] No secrets, tokens or real personal data in code, data files or logs
- [ ] New env vars are in `.env.example` and the README
- [ ] `CHANGELOG.md` updated
- [ ] Commit messages follow [Conventional Commits](https://www.conventionalcommits.org/) (`feat:`, `fix:`, `test:`, `docs:`, `ci:`, `refactor:`, `chore:`)
