# Onboarding summary: DummyJSON Products API (Stage 2)

Status: **draft, waiting for answers to the open questions** before tests are written.

- Source: https://dummyjson.com/docs/products, /docs, /docs/auth (read 2026-12-20)
- Base URL: `https://dummyjson.com`, public demo API, no account needed for `/products`
- Behaviour below marked **observed** comes from a small number of probe calls (about 25), not only from the docs.

## Endpoints

| # | Method | Path | Inputs | Notes |
|---|---|---|---|---|
| 1 | GET | `/products` | `limit`, `skip`, `select`, `sortBy`, `order`, `modifiedAfter`, `modifiedBefore`, `delay` | list shape `{products[], total, skip, limit}`; default limit 30; `limit=0` = all (194 today) |
| 2 | GET | `/products/{id}` | path `id` | single product |
| 3 | GET | `/products/search` | `q` + list params | same list shape |
| 4 | GET | `/products/categories` | none | `[{slug, name, url}]` |
| 5 | GET | `/products/category-list` | none | `["beauty", ...]` |
| 6 | GET | `/products/category/{slug}` | path `slug` + list params | same list shape |
| 7 | POST | `/products/add` | JSON body (product fields) | **simulated**: returns the product with `id` = total + 1, nothing is stored |
| 8 | PUT / PATCH | `/products/{id}` | JSON body | **simulated**: returns the merged product, nothing is stored |
| 9 | DELETE | `/products/{id}` | none | **simulated**: returns the product + `isDeleted: true`, `deletedOn` |
| A1 | POST | `/auth/login` | `username`, `password`, `expiresInMins` | returns `accessToken`, `refreshToken` (+ cookies) |
| A2 | GET | `/auth/me` | Bearer token | current user |
| A3 | POST | `/auth/refresh` | `refreshToken`, `expiresInMins` | new token pair |
| A4 | any | `/auth/products/...` | Bearer token | same products endpoints behind auth |

## Where each input comes from

| Input | Source |
|---|---|
| product `id` | from `GET /products` (never hard-coded except documented boundaries such as 1 and total) |
| category `slug` | from `GET /products/category-list` |
| `q` search term | derived from a real product's title (e.g. a word in it) |
| body for add/update | generated (Faker) |
| `username` / `password` for `/auth/*` | a public demo user from https://dummyjson.com/users, **kept in `.env`, not in code** (question 1) |

## Dependency graph

```mermaid
flowchart LR
  CL[GET /products/category-list] --> CAT[GET /products/category/slug]
  L[GET /products] --> P[GET /products/id]
  L --> S[GET /products/search?q=word from title]
  P --> U[PUT/PATCH /products/id]
  P --> D[DELETE /products/id]
  LOGIN[POST /auth/login] --> ME[GET /auth/me]
  LOGIN --> AP[GET /auth/products/...]
  LOGIN --> R[POST /auth/refresh] --> AP
```

Workflows to chain: browse (category list → category → product → consistency with list/search), catalogue integrity (list total = sum of category totals, every product's category exists), and auth (login → protected product → refresh → protected product again).

## Observed behaviour (probe calls)

| Call | Result |
|---|---|
| `GET /products/0`, `/products/abc`, `/products/999999` | 404 `{"message": "Product with id '…' not found"}` |
| `limit=-1`, `limit=abc` | 400 `Invalid 'limit' - should be a positive number` |
| `order=sideways` | 400 `Invalid 'order' - should be either 'asc' or 'desc'` |
| `sortBy=nosuchfield` | 200, unsorted (silently ignored) |
| `skip=200` (past the end) | 200, empty list, `limit: 0` |
| unknown category | 200, empty list (not 404) |
| `search?q=` (empty) | 200, all products |
| `POST /products/add` with `{}` | 201 `{"id": 195}`, no validation |
| `POST /products/add` with `price: "not-a-number"` | 201, accepted |
| `PATCH /products/1` with `price: -5` | 200, accepted |
| malformed JSON body | 400 with the parser message |
| PUT/DELETE unknown id | 404 |
| `/auth/products/1` without / with an invalid token | 401 `Access Token is required` / `Invalid/Expired Token!` |
| login with a wrong password | **400** `Invalid credentials` (not 401) |
| headers | `x-ratelimit-limit: 100` per window, `cache-control: no-store`, HSTS, `x-content-type-options: nosniff` |
| `delay=1200` | response after ~1.4 s, as documented |

## Test approach (once questions are answered)

- **Contract:** JSON schemas for product, product list, categories, delete response, error, login.
- **Functional:** pagination (limit/skip/limit=0/boundaries), select, sort asc/desc per numeric and text field, search, category, date filters.
- **Negative:** invalid ids, limit, skip, order, unknown sort field, unknown category, malformed JSON.
- **Simulated writes:** add/update/delete return the right shape and echo the input, and the catalogue is **unchanged** afterwards.
- **Auth:** login, me, refresh, protected products with no / invalid / expired token.
- **Data integrity:** totals across endpoints agree, every product's category is in the category list, `discountPercentage`/`rating`/`stock` within sensible ranges, `availabilityStatus` consistent with `stock`.
- **Performance:** response time SLA per endpoint; `delay` used to prove the timeout handling.
- **Etiquette:** at most a few requests per second, no load tests, stay well under 100 requests per window, one retry on 429 honouring the reset header.

## Open questions

1. **Login user:** may the tests use the public demo user from https://dummyjson.com/users (e.g. `emilys`)? You would put the username and password in `.env` and in GitHub Secrets yourself; I never put them in code.
2. **Validation on writes:** the API accepts an empty product, a text price and a negative price (all 201/200). Should these be reported as **bugs** (strict `xfail`, listed in the README), or treated as accepted behaviour of a demo API and documented only?
3. **Status codes:** a wrong password gives 400 (not 401), an unknown category gives 200 with an empty list (not 404), and an unknown `sortBy` is silently ignored. Bugs, or accepted?
4. **Business rules:** is there anything to check beyond the docs, for example a price must be above 0, `discountPercentage` between 0 and 100, `stock` 0 means "Out of Stock"? If you have no extra rules, I will use these common-sense ones and label them as assumptions.
5. **Response-time SLA:** 1500 ms per request OK?
6. **Scope:** products + auth only, or also other DummyJSON resources (carts, users) for cross-resource workflows?
