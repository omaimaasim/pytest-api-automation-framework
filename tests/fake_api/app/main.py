"""Local fake API used to prove the framework end to end (Stage 1).

It deliberately covers the scenarios a real product API has: login + roles,
API keys, CRUD with validation, ownership (IDOR protection), chained resources
(users -> orders -> payments), business rules, pagination, a 202-then-poll async
job, webhooks, file upload/download, GraphQL, transient 503s, 429 rate limiting,
security headers and one consistent error format.

It is test infrastructure, not a product: state lives in memory per app instance.
"""

import contextlib
import hashlib
import logging
import re
import secrets
import threading
import time
from dataclasses import dataclass, field
from datetime import UTC, datetime
from decimal import Decimal
from typing import Annotated, Any, Literal

import httpx
import strawberry
from fastapi import Depends, FastAPI, File, Header, Query, Request, Response, UploadFile
from fastapi.exceptions import RequestValidationError
from fastapi.responses import JSONResponse
from pydantic import BaseModel, ConfigDict, Field, field_validator
from starlette.exceptions import HTTPException as StarletteHTTPException
from strawberry.fastapi import GraphQLRouter

TOKEN_TTL_S = 3600
MAX_FILE_BYTES = 1_000_000
PAYMENT_LIMIT = Decimal("10000.00")
REPORT_POLLS_UNTIL_DONE = 2
EMAIL_RE = re.compile(r"^[^@\s]+@[^@\s]+\.[A-Za-z]{2,}$")

ACCOUNTS = {
    "admin": {"password": "admin-pass", "role": "admin"},
    "alice": {"password": "alice-pass", "role": "user"},
    "bob": {"password": "bob-pass", "role": "user"},
}
API_KEYS = {"local-test-key": "service"}


# ---------------------------------------------------------------------- errors
class ApiError(Exception):
    def __init__(
        self, status: int, code: str, message: str, headers: dict[str, str] | None = None
    ) -> None:
        self.status, self.code, self.message, self.headers = status, code, message, headers or {}


def error_body(code: str, message: str, details: Any = None) -> dict[str, Any]:
    body: dict[str, Any] = {"error": {"code": code, "message": message}}
    if details is not None:
        body["error"]["details"] = details
    return body


# ---------------------------------------------------------------------- state
@dataclass
class Principal:
    name: str
    role: str  # admin | user | service


@dataclass
class Store:
    lock: threading.Lock = field(default_factory=threading.Lock)
    tokens: dict[str, tuple[Principal, float]] = field(default_factory=dict)
    users: dict[int, dict[str, Any]] = field(default_factory=dict)
    orders: dict[int, dict[str, Any]] = field(default_factory=dict)
    payments: dict[str, dict[str, Any]] = field(default_factory=dict)
    reports: dict[str, dict[str, Any]] = field(default_factory=dict)
    files: dict[str, dict[str, Any]] = field(default_factory=dict)
    counters: dict[str, int] = field(default_factory=dict)
    next_id: int = 1

    def new_id(self) -> int:
        with self.lock:
            value = self.next_id
            self.next_id += 1
            return value

    def bump(self, key: str) -> int:
        with self.lock:
            self.counters[key] = self.counters.get(key, 0) + 1
            return self.counters[key]


# ---------------------------------------------------------------------- schemas
class StrictModel(BaseModel):
    model_config = ConfigDict(extra="forbid", str_strip_whitespace=True)


class LoginIn(StrictModel):
    username: str = Field(min_length=1, max_length=64)
    password: str = Field(min_length=1, max_length=128)


class UserIn(StrictModel):
    name: str = Field(min_length=2, max_length=50)
    email: str = Field(max_length=254)
    age: int | None = Field(default=None, ge=18, le=120)
    role: Literal["user", "admin"] = "user"

    @field_validator("email")
    @classmethod
    def valid_email(cls, value: str) -> str:
        if not EMAIL_RE.match(value):
            raise ValueError("must be a valid email address")
        return value.lower()


class UserPatch(StrictModel):
    name: str | None = Field(default=None, min_length=2, max_length=50)
    email: str | None = Field(default=None, max_length=254)
    age: int | None = Field(default=None, ge=18, le=120)

    @field_validator("email")
    @classmethod
    def valid_email(cls, value: str | None) -> str | None:
        if value is not None and not EMAIL_RE.match(value):
            raise ValueError("must be a valid email address")
        return value.lower() if value else value


class OrderItemIn(StrictModel):
    sku: str = Field(pattern=r"^[A-Z0-9-]{3,20}$")
    quantity: int = Field(ge=1, le=100)
    unit_price: Decimal = Field(gt=0, max_digits=10, decimal_places=2)


class OrderIn(StrictModel):
    user_id: int = Field(ge=1)
    items: list[OrderItemIn] = Field(min_length=1, max_length=50)
    currency: Literal["USD", "EUR", "PKR"] = "USD"


class PaymentIn(StrictModel):
    method: Literal["card", "wallet"]
    callback_url: str | None = None


class ReportIn(StrictModel):
    type: Literal["users_summary"]


# ---------------------------------------------------------------------- app
def create_app() -> FastAPI:  # noqa: PLR0915 - one cohesive fake service
    # GraphQL errors are part of the contract under test; keep them out of the logs.
    logging.getLogger("strawberry.execution").setLevel(logging.CRITICAL)
    store = Store()
    app = FastAPI(title="Fake API", version="1.0.0", docs_url=None, redoc_url=None)
    app.state.store = store

    # ------------------------------------------------------------ middleware
    @app.middleware("http")
    async def security_and_content_type(request: Request, call_next: Any) -> Response:
        has_body = request.headers.get("content-length", "0") != "0" or (
            "transfer-encoding" in request.headers
        )
        is_body_method = request.method in {"POST", "PUT", "PATCH"} and has_body
        json_only = request.url.path.startswith(("/users", "/orders", "/auth", "/reports"))
        content_type = request.headers.get("content-type", "")
        if is_body_method and json_only and not content_type.startswith("application/json"):
            response: Response = JSONResponse(
                error_body("unsupported_media_type", "Content-Type must be application/json"), 415
            )
        else:
            response = await call_next(request)
        response.headers["X-Content-Type-Options"] = "nosniff"
        response.headers["X-Frame-Options"] = "DENY"
        response.headers["Cache-Control"] = "no-store"
        if "x-request-id" in request.headers:
            response.headers["X-Request-ID"] = request.headers["x-request-id"]
        return response

    # ------------------------------------------------------------ error handlers
    @app.exception_handler(ApiError)
    async def api_error(_: Request, exc: ApiError) -> JSONResponse:
        return JSONResponse(error_body(exc.code, exc.message), exc.status, headers=exc.headers)

    @app.exception_handler(RequestValidationError)
    async def validation_error(_: Request, exc: RequestValidationError) -> JSONResponse:
        errors = exc.errors()
        if any(e.get("type") == "json_invalid" for e in errors):
            return JSONResponse(error_body("malformed_json", "Request body is not valid JSON"), 400)
        details = [
            {"field": ".".join(str(p) for p in e["loc"] if p != "body"), "issue": e["msg"]}
            for e in errors
        ]
        return JSONResponse(
            error_body("validation_error", "Request validation failed", details), 422
        )

    @app.exception_handler(StarletteHTTPException)
    async def http_error(_: Request, exc: StarletteHTTPException) -> JSONResponse:
        codes = {404: "not_found", 405: "method_not_allowed"}
        return JSONResponse(
            error_body(codes.get(exc.status_code, "http_error"), str(exc.detail)),
            exc.status_code,
            headers=getattr(exc, "headers", None),
        )

    @app.exception_handler(Exception)
    async def unexpected(_: Request, exc: Exception) -> JSONResponse:  # never leak stack traces
        return JSONResponse(error_body("internal_error", "Unexpected server error"), 500)

    # ------------------------------------------------------------ auth
    def principal(
        authorization: Annotated[str | None, Header()] = None,
        x_api_key: Annotated[str | None, Header()] = None,
    ) -> Principal:
        if x_api_key is not None:
            if x_api_key in API_KEYS:
                return Principal(name="api-key-client", role=API_KEYS[x_api_key])
            raise ApiError(401, "invalid_api_key", "API key is not valid")
        if not authorization or not authorization.startswith("Bearer "):
            raise ApiError(
                401, "unauthenticated", "Missing bearer token", {"WWW-Authenticate": "Bearer"}
            )
        token = authorization.removeprefix("Bearer ").strip()
        entry = store.tokens.get(token)
        if entry is None:
            raise ApiError(
                401, "invalid_token", "Token is not valid", {"WWW-Authenticate": "Bearer"}
            )
        who, expires_at = entry
        if time.time() >= expires_at:
            raise ApiError(
                401, "token_expired", "Token has expired", {"WWW-Authenticate": "Bearer"}
            )
        return who

    def writer(who: Annotated[Principal, Depends(principal)]) -> Principal:
        if who.role == "service":
            raise ApiError(403, "forbidden", "API key clients are read-only")
        return who

    def admin_only(who: Annotated[Principal, Depends(principal)]) -> Principal:
        if who.role != "admin":
            raise ApiError(403, "forbidden", "Admin role required")
        return who

    Who = Annotated[Principal, Depends(principal)]  # noqa: N806 - type alias
    Writer = Annotated[Principal, Depends(writer)]  # noqa: N806 - type alias

    def visible_user(user_id: int, who: Principal) -> dict[str, Any]:
        user = store.users.get(user_id)
        # Not found and not yours look the same: no information leak (BOLA protection).
        if user is None or (who.role == "user" and user["owner"] != who.name):
            raise ApiError(404, "not_found", f"User {user_id} not found")
        return user

    def visible_order(order_id: int, who: Principal) -> dict[str, Any]:
        order = store.orders.get(order_id)
        if order is None or (who.role == "user" and order["owner"] != who.name):
            raise ApiError(404, "not_found", f"Order {order_id} not found")
        return order

    # ------------------------------------------------------------ health / auth routes
    @app.get("/health")
    def health() -> dict[str, str]:
        return {"status": "ok"}

    @app.post("/auth/login")
    def login(body: LoginIn) -> dict[str, Any]:
        account = ACCOUNTS.get(body.username)
        if account is None or not secrets.compare_digest(account["password"], body.password):
            raise ApiError(401, "invalid_credentials", "Username or password is incorrect")
        token = secrets.token_urlsafe(24)
        store.tokens[token] = (Principal(body.username, account["role"]), time.time() + TOKEN_TTL_S)
        return {"access_token": token, "token_type": "Bearer", "expires_in": TOKEN_TTL_S}

    @app.post("/auth/logout", status_code=204)
    def logout(authorization: Annotated[str, Header()], _: Who) -> Response:
        store.tokens.pop(authorization.removeprefix("Bearer ").strip(), None)
        return Response(status_code=204)

    @app.post("/_test/expired-token")
    def expired_token() -> dict[str, str]:
        """Test hook: a token that is already expired (lets tests check 401 without waiting)."""
        token = secrets.token_urlsafe(24)
        store.tokens[token] = (Principal("alice", "user"), time.time() - 1)
        return {"access_token": token}

    # ------------------------------------------------------------ users
    def user_out(user: dict[str, Any]) -> dict[str, Any]:
        return {k: v for k, v in user.items() if k != "owner"}

    @app.post("/users", status_code=201)
    def create_user(body: UserIn, who: Writer, response: Response) -> dict[str, Any]:
        if body.role == "admin" and who.role != "admin":
            raise ApiError(403, "forbidden", "Only admins can create admin users")
        with store.lock:
            if any(u["email"] == body.email for u in store.users.values()):
                raise ApiError(409, "duplicate_email", "A user with this email already exists")
        user_id = store.new_id()
        user = {
            "id": user_id,
            **body.model_dump(),
            "owner": who.name,
            "created_at": datetime.now(UTC).isoformat(),
        }
        store.users[user_id] = user
        response.headers["Location"] = f"/users/{user_id}"
        return user_out(user)

    @app.get("/users")
    def list_users(
        who: Who,
        page: Annotated[int, Query(ge=1)] = 1,
        size: Annotated[int, Query(ge=1, le=100)] = 10,
        role: Literal["user", "admin"] | None = None,
        search: Annotated[str | None, Query(max_length=50)] = None,
    ) -> dict[str, Any]:
        items = [
            u
            for u in sorted(store.users.values(), key=lambda u: u["id"])
            if (who.role != "user" or u["owner"] == who.name)
            and (role is None or u["role"] == role)
            and (search is None or search.lower() in u["name"].lower())
        ]
        start = (page - 1) * size
        return {
            "items": [user_out(u) for u in items[start : start + size]],
            "page": page,
            "size": size,
            "total": len(items),
        }

    @app.get("/users/{user_id}")
    def get_user(user_id: int, who: Who) -> dict[str, Any]:
        return user_out(visible_user(user_id, who))

    @app.put("/users/{user_id}")
    def replace_user(user_id: int, body: UserIn, who: Writer) -> dict[str, Any]:
        user = visible_user(user_id, who)
        if body.role != user["role"] and who.role != "admin":
            raise ApiError(403, "forbidden", "Only admins can change roles")
        if any(u["email"] == body.email and u["id"] != user_id for u in store.users.values()):
            raise ApiError(409, "duplicate_email", "A user with this email already exists")
        user.update(body.model_dump())  # PUT replaces every field (age resets if omitted)
        return user_out(user)

    @app.patch("/users/{user_id}")
    def update_user(user_id: int, body: UserPatch, who: Writer) -> dict[str, Any]:
        user = visible_user(user_id, who)
        changes = body.model_dump(exclude_unset=True)
        if changes.get("email") and any(
            u["email"] == changes["email"] and u["id"] != user_id for u in store.users.values()
        ):
            raise ApiError(409, "duplicate_email", "A user with this email already exists")
        user.update(changes)  # PATCH changes only the given fields
        return user_out(user)

    @app.delete("/users/{user_id}", status_code=204)
    def delete_user(user_id: int, who: Writer) -> Response:
        visible_user(user_id, who)
        if any(o["user_id"] == user_id and o["status"] == "created" for o in store.orders.values()):
            raise ApiError(
                409, "has_open_orders", "Cancel or pay open orders before deleting the user"
            )
        store.users.pop(user_id, None)
        return Response(status_code=204)

    # ------------------------------------------------------------ orders & payments
    @app.post("/orders", status_code=201)
    def create_order(body: OrderIn, who: Writer, response: Response) -> dict[str, Any]:
        try:
            visible_user(body.user_id, who)
        except ApiError:
            raise ApiError(422, "unknown_user", f"User {body.user_id} does not exist") from None
        items = [i.model_dump(mode="json") for i in body.items]
        total = sum((i.unit_price * i.quantity for i in body.items), Decimal("0"))
        order_id = store.new_id()
        order = {
            "id": order_id,
            "user_id": body.user_id,
            "items": items,
            "currency": body.currency,
            "total": f"{total:.2f}",
            "status": "created",
            "owner": who.name,
        }
        store.orders[order_id] = order
        response.headers["Location"] = f"/orders/{order_id}"
        return {k: v for k, v in order.items() if k != "owner"}

    @app.get("/orders/{order_id}")
    def get_order(order_id: int, who: Who) -> dict[str, Any]:
        order = visible_order(order_id, who)
        return {k: v for k, v in order.items() if k != "owner"}

    @app.post("/orders/{order_id}/cancel")
    def cancel_order(order_id: int, who: Writer) -> dict[str, Any]:
        order = visible_order(order_id, who)
        if order["status"] == "paid":
            raise ApiError(409, "invalid_state", "A paid order cannot be cancelled")
        order["status"] = "cancelled"
        return {k: v for k, v in order.items() if k != "owner"}

    def send_webhook(url: str, payload: dict[str, Any]) -> None:
        def _post() -> None:
            with contextlib.suppress(httpx.HTTPError):  # best-effort delivery in the fake
                httpx.post(url, json=payload, timeout=5)

        threading.Thread(target=_post, daemon=True).start()

    @app.post("/orders/{order_id}/pay", status_code=201)
    def pay_order(
        order_id: int,
        body: PaymentIn,
        who: Writer,
        idempotency_key: Annotated[str | None, Header()] = None,
    ) -> dict[str, Any]:
        order = visible_order(order_id, who)
        if idempotency_key and idempotency_key in store.payments:
            existing = store.payments[idempotency_key]
            if existing["order_id"] != order_id:
                raise ApiError(
                    422, "idempotency_key_reused", "Idempotency key used for another order"
                )
            return existing
        if order["status"] != "created":
            raise ApiError(409, "invalid_state", f"Order is {order['status']} and cannot be paid")
        if Decimal(order["total"]) > PAYMENT_LIMIT:
            raise ApiError(402, "payment_declined", "Amount exceeds the single-payment limit")
        payment = {
            "payment_id": f"pay_{secrets.token_hex(6)}",
            "order_id": order_id,
            "amount": order["total"],
            "currency": order["currency"],
            "status": "captured",
        }
        order["status"] = "paid"
        store.payments[idempotency_key or payment["payment_id"]] = payment
        if body.callback_url:
            send_webhook(body.callback_url, {"event": "payment.captured", **payment})
        return payment

    # ------------------------------------------------------------ async reports (202 then poll)
    @app.post("/reports", status_code=202)
    def start_report(body: ReportIn, who: Who, response: Response) -> dict[str, Any]:
        job_id = secrets.token_hex(8)
        store.reports[job_id] = {
            "job_id": job_id,
            "type": body.type,
            "status": "pending",
            "polls": 0,
            "owner": who.name,
        }
        response.headers["Location"] = f"/reports/{job_id}"
        return {"job_id": job_id, "status": "pending"}

    @app.get("/reports/{job_id}")
    def report_status(job_id: str, who: Who) -> dict[str, Any]:
        job = store.reports.get(job_id)
        if job is None or (who.role == "user" and job["owner"] != who.name):
            raise ApiError(404, "not_found", "Report not found")
        job["polls"] += 1
        if job["polls"] > REPORT_POLLS_UNTIL_DONE:
            visible = [
                u for u in store.users.values() if who.role != "user" or u["owner"] == who.name
            ]
            job["status"] = "done"
            job["result"] = {"user_count": len(visible)}
        return {k: v for k, v in job.items() if k not in {"polls", "owner"}}

    # ------------------------------------------------------------ files
    @app.post("/files", status_code=201)
    async def upload(who: Writer, file: Annotated[UploadFile, File()]) -> dict[str, Any]:
        content = await file.read()
        if len(content) > MAX_FILE_BYTES:
            raise ApiError(413, "file_too_large", f"Files must be at most {MAX_FILE_BYTES} bytes")
        if not content:
            raise ApiError(422, "empty_file", "File is empty")
        file_id = secrets.token_hex(8)
        store.files[file_id] = {
            "id": file_id,
            "filename": file.filename,
            "content_type": file.content_type,
            "content": content,
            "owner": who.name,
        }
        return {
            "id": file_id,
            "filename": file.filename,
            "size": len(content),
            "sha256": hashlib.sha256(content).hexdigest(),
        }

    @app.get("/files/{file_id}")
    def download(file_id: str, who: Who) -> Response:
        meta = store.files.get(file_id)
        if meta is None or (who.role == "user" and meta["owner"] != who.name):
            raise ApiError(404, "not_found", "File not found")
        return Response(
            meta["content"],
            media_type=meta["content_type"] or "application/octet-stream",
            headers={"Content-Disposition": f'attachment; filename="{meta["filename"]}"'},
        )

    # ------------------------------------------------------------ resilience scenarios
    @app.get("/unstable")
    def unstable(key: str, fail_times: Annotated[int, Query(ge=0, le=5)] = 2) -> JSONResponse:
        """Returns 503 for the first ``fail_times`` calls per key, then 200."""
        count = store.bump(f"unstable:{key}")
        if count <= fail_times:
            return JSONResponse(error_body("unavailable", "Temporarily unavailable"), 503)
        return JSONResponse({"status": "ok", "attempt": count})

    @app.get("/rate-limited")
    def rate_limited(key: str) -> JSONResponse:
        """First call per key gets 429 with Retry-After: 1, then 200."""
        if store.bump(f"rate:{key}") == 1:
            return JSONResponse(
                error_body("rate_limited", "Too many requests"), 429, headers={"Retry-After": "1"}
            )
        return JSONResponse({"status": "ok"})

    # ------------------------------------------------------------ GraphQL
    @strawberry.type
    class GqlUser:
        id: int
        name: str
        email: str
        role: str

    def gql_principal(info: strawberry.types.Info) -> Principal:
        request: Request = info.context["request"]
        return principal(
            authorization=request.headers.get("authorization"),
            x_api_key=request.headers.get("x-api-key"),
        )

    def to_gql(user: dict[str, Any]) -> GqlUser:
        return GqlUser(id=user["id"], name=user["name"], email=user["email"], role=user["role"])

    @strawberry.type
    class GqlQuery:
        @strawberry.field
        def user(self, info: strawberry.types.Info, id: int) -> GqlUser | None:
            who = gql_principal(info)
            try:
                return to_gql(visible_user(id, who))
            except ApiError:
                return None

    @strawberry.type
    class GqlMutation:
        @strawberry.mutation
        def create_user(self, info: strawberry.types.Info, name: str, email: str) -> GqlUser:
            who = gql_principal(info)
            data = UserIn(name=name, email=email)  # same validation rules as REST
            if any(u["email"] == data.email for u in store.users.values()):
                raise ValueError("A user with this email already exists")
            user_id = store.new_id()
            user = {
                "id": user_id,
                **data.model_dump(),
                "owner": who.name,
                "created_at": datetime.now(UTC).isoformat(),
            }
            store.users[user_id] = user
            return to_gql(user)

    app.include_router(
        GraphQLRouter(strawberry.Schema(query=GqlQuery, mutation=GqlMutation)), prefix="/graphql"
    )
    return app
