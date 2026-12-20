# Test plan: DummyJSON Products API (Stage 2)

- Target: https://dummyjson.com (public demo API). Onboarding, observed behaviour and decisions: [ONBOARDING_DUMMYJSON_PRODUCTS.md](ONBOARDING_DUMMYJSON_PRODUCTS.md)
- Suite: `tests/dummyjson/`, run with `ENV=dummyjson` (74 tests). Every ID below is the `@pytest.mark.tc` of a test and the test-case ID in the Allure report.
- Etiquette: 2 workers, at most ~4 requests per second each (`min_interval_s`), the catalogue is fetched once per worker and reused, no load testing.

## Techniques

| Technique | Where |
|---|---|
| Equivalence partitioning | valid / invalid ids, limits, sort orders (`DJ-PRD-N01..N03`) |
| Boundary values | first page, single item, last full page, skip past the end, `modifiedAfter` boundary (`DJ-PRD-003`, `DJ-PRD-005`, `DJ-PRD-010`) |
| Oracle: the catalogue | every list, search, sort, category and filter result is compared with the full catalogue, not only checked for status 200 |
| Business rules (agreed assumptions) | ranges and consistency over all products (`DJ-BR-*`) |
| Error guessing / security | malformed JSON, missing / invalid token, leaked password or stack traces, https media (`DJ-SEC-*`, `DJ-AUTH-002`) |

## Scenarios

### Products: read
| ID | Scenario |
|---|---|
| DJ-PRD-001 | Default list: 30 products, correct `total/skip/limit`, schema, same order as the catalogue |
| DJ-PRD-002 | Get one product: schema, strict model, identical to its catalogue entry |
| DJ-PRD-003 | `limit`/`skip` slices: first page, second page, single item, last full page |
| DJ-PRD-004 | `limit=0` returns every product, ids unique |
| DJ-PRD-005 | `skip` past the end: empty page, total unchanged |
| DJ-PRD-006 | `select` returns only `id` and the chosen fields |
| DJ-PRD-007 | Sort by price / rating / title, asc and desc, over the whole catalogue (titles: natural, case-insensitive order) |
| DJ-PRD-008 | Search is case-insensitive and every result mentions the term |
| DJ-PRD-009 | Search without matches: empty page |
| DJ-PRD-010 | `modifiedAfter` returns exactly the products updated at or after the cutoff |
| DJ-CAT-001 | `categories` and `category-list` agree (schema, same order) |
| DJ-CAT-002 | A category returns exactly that category's products |

### Products: errors and simulated writes
| ID | Scenario |
|---|---|
| DJ-PRD-N01 | Unknown / zero / negative / non-numeric id → 404 naming the id |
| DJ-PRD-N02 | Invalid `limit` → 400 |
| DJ-PRD-N03 | Invalid `order` → 400 |
| DJ-PRD-N04 | Malformed JSON body → 400 |
| DJ-PRD-N05 | PUT / PATCH / DELETE of an unknown id → 404 |
| DJ-PRD-W01 | Add → 201, next id, sent fields echoed |
| DJ-PRD-W02 | PUT / PATCH → new value returned, other returned fields unchanged |
| DJ-PRD-W03 | Delete → product with `isDeleted: true` and an ISO `deletedOn` |
| DJ-PRD-W04 | After update + delete + add, the catalogue is unchanged (writes are simulated) |

### Data integrity and business rules (whole catalogue)
| ID | Scenario |
|---|---|
| DJ-INT-001 | Every product matches the strict product contract |
| DJ-INT-002 | ids and SKUs are unique |
| DJ-INT-003 | Every product's category exists |
| DJ-INT-004 | Every category has products; counts add up to the total |
| DJ-INT-005 | Category endpoint totals agree with the catalogue |
| DJ-BR-001 | price > 0, discount 0–100 %, rating 0–5, stock ≥ 0, min. order ≥ 1, weight and dimensions > 0 |
| DJ-BR-002 | "Out of Stock" ⇔ stock 0 |
| DJ-BR-003 | Review ratings 1–5, reviewer emails valid |
| DJ-BR-004 | `createdAt` is not after `updatedAt` |

### Auth, workflows, performance, security
| ID | Scenario |
|---|---|
| DJ-AUTH-001 | Login returns the user and two different tokens (schema, strict model) |
| DJ-AUTH-002 | Login response never contains the password |
| DJ-AUTH-003 | `/auth/me` returns the logged-in user |
| DJ-AUTH-004 | `/auth/products` without / with an invalid token → 401 with the documented message |
| DJ-AUTH-005 | `/auth/products/{id}` with a token equals the public product |
| DJ-AUTH-006 | Invalid refresh token is rejected |
| DJ-WF-001 | Session: login → me → refresh → me with the new token |
| DJ-WF-002 | Browse: category list → category → product → find it by search |
| DJ-PERF-001 | list, get, search, category-list within the 1500 ms SLA |
| DJ-PERF-002 | `delay=1000` slows the response as documented |
| DJ-SEC-001 | Every image, thumbnail and QR link uses https |
| DJ-SEC-002 | HSTS, `nosniff` and JSON content type headers present |
| DJ-SEC-003 | Error bodies leak no stack traces |

### Known bugs (strict `xfail`)
| ID | Bug |
|---|---|
| DJ-BUG-001 | `POST /products/add` accepts an empty product (201) |
| DJ-BUG-002 | `POST /products/add` accepts a text price (201) |
| DJ-BUG-003 | `PATCH /products/{id}` accepts a negative price (200) |
| DJ-BUG-004 | Wrong password returns 400 instead of 401 |
| DJ-BUG-005 | Unknown category returns 200 with an empty list instead of 404 |
| DJ-BUG-006 | Unknown `sortBy` field is silently ignored |
| DJ-BUG-007 | Same stock level, different `availabilityStatus` (stock 7: "In Stock" for products 58, 88, 136; "Low Stock" for 15, 64, 189) |
| DJ-BUG-008 | PUT / PATCH return a partial product: 11 fields missing (sku, reviews, meta, dimensions, …), although the docs promise the full product |

Observations that are **not** reported as bugs (reasonable, undocumented behaviour): `limit=1.5` is rounded down to 1; an empty `order` falls back to the default; `modifiedAfter` includes the cutoff time itself.

## Coverage matrix

| Endpoint | Positive | Negative | Contract | Business rule | Auth | Workflow | Perf | Bug found |
|---|---|---|---|---|---|---|---|---|
| `GET /products` (+ limit, skip, select, sort, modifiedAfter) | ✔ | ✔ | ✔ | ✔ | — | ✔ | ✔ | DJ-BUG-006, 007 |
| `GET /products/{id}` | ✔ | ✔ | ✔ | — | — | ✔ | ✔ | — |
| `GET /products/search` | ✔ | ✔ | ✔ | — | — | ✔ | ✔ | — |
| `GET /products/categories`, `/category-list` | ✔ | — | ✔ | ✔ | — | ✔ | ✔ | — |
| `GET /products/category/{slug}` | ✔ | ✔ | — | ✔ | — | ✔ | — | DJ-BUG-005 |
| `POST /products/add` | ✔ | ✔ | — | ✔ | — | ✔ | — | DJ-BUG-001, 002 |
| `PUT` / `PATCH /products/{id}` | ✔ | ✔ | ✔ | ✔ | — | ✔ | — | DJ-BUG-003, 008 |
| `DELETE /products/{id}` | ✔ | ✔ | ✔ | — | — | ✔ | — | — |
| `POST /auth/login` | ✔ | ✔ | ✔ | — | ✔ | ✔ | — | DJ-BUG-004 |
| `GET /auth/me` | ✔ | — | — | — | ✔ | ✔ | — | — |
| `POST /auth/refresh` | ✔ | ✔ | ✔ | — | ✔ | ✔ | — | — |
| `/auth/products/...` | ✔ | ✔ | ✔ | — | ✔ | — | — | — |
