# Test plan: fake API (Stage 1 reference suite)

The fake API (`tests/fake_api/app`) exists to prove the framework end to end before any real API is onboarded. This plan follows the same format every real API will use: scenario list with traceable IDs, the techniques used, and a coverage matrix.

Each ID appears in the test code as `@pytest.mark.tc("ID")` and in the Allure report as the test case ID.

## Techniques

| Technique | Where |
|---|---|
| Equivalence partitioning | valid vs invalid emails, roles, content types (`USR-N01`, `USR-N05`) |
| Boundary value analysis | name length 1/2/50/51, age 17/18/120/121, quantity 0/1/100/101, file size 0/1 B/1 MB/1 MB+1 (`USR-N01`, `USR-N02`, `WF-N05`, `FILE-001`, `FILE-N01`) |
| Decision table | order total = Σ quantity × unit price (`BR-ORD-01`, data in `tests/fake_api/data/order_totals.yaml`) |
| State transition | order: created → paid / cancelled; invalid transitions rejected (`WF-N01`, `WF-N02`) |
| Error guessing / security | injection strings, IDOR, privilege escalation, leaked internals (`SEC-*`, `AUTH-009`, `AUTH-012`) |

## Scenarios

### Users (single API)
| ID | Scenario |
|---|---|
| USR-001 | Create user → 201, Location header, schema, data persisted (read back) |
| USR-002 | Get user returns the same representation as create |
| USR-003 | Email is normalised to lower case |
| USR-004 | PUT replaces the whole resource (omitted optional field resets) |
| USR-005 | PATCH changes only the given fields |
| USR-006 | DELETE → 204, then 404; second DELETE → 404 |
| USR-007 | Pagination: page size, total, last page, page past the end is empty |
| USR-008 | Search filter returns only matches |
| USR-N01 | 15 invalid payloads → 422 naming the wrong field (data-driven, `invalid_users.yaml`) |
| USR-N02 | Valid boundaries (min/max name length, min/max age) → 201 |
| USR-N03 | Duplicate email (case-insensitive) → 409 |
| USR-N04 | Malformed JSON → 400 |
| USR-N05 | Non-JSON content types → 415 |
| USR-N06 | Unsupported methods on the collection → 405 |
| USR-N07 | Unknown / non-numeric / negative IDs → 404 / 422 |
| USR-N08 | Invalid pagination and filter values → 422 |
| USR-N09 | PATCH to someone else's email → 409 |

### Authentication and authorization
| ID | Scenario |
|---|---|
| AUTH-001 | Valid login returns a Bearer token |
| AUTH-002 | Wrong password / unknown user / wrong case → 401 with a message that does not reveal which part was wrong |
| AUTH-003 | No token → 401 with `WWW-Authenticate: Bearer` |
| AUTH-004 | Invalid token or wrong scheme → 401 |
| AUTH-005 | Expired token → 401 `token_expired` |
| AUTH-006 | Token rejected after logout |
| AUTH-007 | API-key client can read, cannot write (403) |
| AUTH-008 | Invalid API key → 401 |
| AUTH-009 | User cannot read/change/delete another user's record (IDOR/BOLA → 404) |
| AUTH-010 | Lists only show the caller's own records |
| AUTH-011 | Admin can read every record |
| AUTH-012 | Normal user cannot escalate to admin (create, PUT, PATCH) |
| AUTH-013 | Admin can create admin users |

### Orders, payments, workflows (chaining)
| ID | Scenario |
|---|---|
| WF-001 | Checkout: create user → create order → verify total → pay → order is paid |
| WF-003 | Same Idempotency-Key does not charge twice |
| BR-ORD-01 | Order total calculation (decision table, 4 cases) |
| BR-ORD-02 | Order keeps the requested currency (USD/EUR/PKR) |
| BR-PAY-01 | Payment above the single-payment limit → 402, order stays open |
| WF-N01 | Cancelled order cannot be paid |
| WF-N02 | Paid order cannot be cancelled or paid twice |
| WF-N03 | Cannot order for another user's customer |
| WF-N04 | User with an open order cannot be deleted |
| WF-N05 | Invalid order lines (6 cases) → 422 |
| WF-N06 | Deleted user cannot receive new orders |

### Async, webhooks, files, GraphQL
| ID | Scenario |
|---|---|
| ASYNC-001 | Report job → 202 + Location, polled until done |
| ASYNC-002 | Payment sends a `payment.captured` webhook to the callback URL |
| FILE-001 | Upload/download is byte-for-byte identical (1 B, 1 KB, just under limit) |
| FILE-N01 | Empty file → 422, over limit → 413 |
| GQL-001 | Query returns a user created over REST |
| GQL-002 | Mutation creates a user visible over REST |
| GQL-N01 | Mutation applies the same validation as REST |
| GQL-N02 | Unknown field / wrong variable type → errors |
| GQL-N03 | No token → auth error |
| GQL-N04 | Cannot read another user's record |

### Contract, resilience, security, i18n, performance
| ID | Scenario |
|---|---|
| CON-001 | Every success response matches its JSON schema |
| CON-002 | Every error status (400–422) uses the common error schema |
| RES-001 | Transient 503 on GET is retried until success |
| RES-002 | Retries are bounded; the last failure is reported |
| RES-003 | 429 is retried after `Retry-After` |
| SEC-001 | Security headers on success and error responses |
| SEC-002 | Injection strings are stored as plain data (6 payloads) |
| SEC-003 | Errors do not leak stack traces or internals |
| SEC-004 | Responses do not expose internal fields |
| SEC-005 | Correlation ID is echoed for tracing |
| I18N-001 | Names from 8 locales round-trip unchanged |
| PERF-001 | Key endpoints respond within the configured SLA |

## Coverage matrix

✔ = covered by at least one test. — = not applicable to that endpoint.

| Endpoint | Positive | Negative / boundary | Auth / roles | IDOR | Contract | Business rule | Workflow | Security | Perf |
|---|---|---|---|---|---|---|---|---|---|
| `POST /auth/login` | ✔ | ✔ | — | — | ✔ | — | ✔ | ✔ | — |
| `POST /auth/logout` | ✔ | — | ✔ | — | — | — | ✔ | — | — |
| `POST /users` | ✔ | ✔ | ✔ | — | ✔ | ✔ | ✔ | ✔ | — |
| `GET /users` | ✔ | ✔ | ✔ | ✔ | ✔ | — | — | ✔ | ✔ |
| `GET /users/{id}` | ✔ | ✔ | ✔ | ✔ | ✔ | — | ✔ | ✔ | ✔ |
| `PUT /users/{id}` | ✔ | — | ✔ | — | — | ✔ | — | ✔ | — |
| `PATCH /users/{id}` | ✔ | ✔ | ✔ | ✔ | — | ✔ | — | ✔ | — |
| `DELETE /users/{id}` | ✔ | ✔ | ✔ | ✔ | ✔ | ✔ | ✔ | — | — |
| `POST /orders` | ✔ | ✔ | — | ✔ | ✔ | ✔ | ✔ | — | ✔ |
| `GET /orders/{id}` | ✔ | — | — | — | — | ✔ | ✔ | — | ✔ |
| `POST /orders/{id}/cancel` | ✔ | ✔ | — | — | — | ✔ | ✔ | — | — |
| `POST /orders/{id}/pay` | ✔ | ✔ | — | — | ✔ | ✔ | ✔ | — | — |
| `POST /reports` + `GET /reports/{id}` | ✔ | — | — | — | — | — | ✔ | — | — |
| `POST /files` + `GET /files/{id}` | ✔ | ✔ | — | — | ✔ | ✔ | — | — | — |
| `POST /graphql` | ✔ | ✔ | ✔ | ✔ | — | ✔ | — | — | — |
| `GET /unstable`, `GET /rate-limited` | ✔ | ✔ | — | — | — | — | — | — | — |

Known gaps, intentionally left out because the fake API has no such behaviour: multi-tenant isolation, API versioning (`v1`/`v2`), cursor pagination, message queues. Their approach is documented in [ARCHITECTURE.md](ARCHITECTURE.md#scenario-playbook) and they get tests when a real API needs them.
