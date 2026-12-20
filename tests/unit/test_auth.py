import base64
import json
from urllib.parse import parse_qs

import httpx
import pytest

from apiframework.auth.factory import build_auth, register_auth
from apiframework.auth.strategies import (
    ApiKeyAuth,
    BearerAuth,
    CachedToken,
    CookieSessionAuth,
    HmacAuth,
    NoAuth,
    OAuth2Auth,
    TokenCache,
    TokenEndpointAuth,
    jwt_expiry,
)
from apiframework.config.settings import AuthConfig
from apiframework.core.errors import AuthError, ConfigError, TokenExpiredError
from tests.unit.conftest import BASE_URL, make_config


def _jwt(exp: int) -> str:
    def enc(obj: dict[str, object]) -> str:
        return base64.urlsafe_b64encode(json.dumps(obj).encode()).decode().rstrip("=")

    return f"{enc({'alg': 'none'})}.{enc({'exp': exp})}.sig"


class FakeAuthServer:
    """Token endpoint + protected resource, counting logins."""

    def __init__(self, token_status: int = 200, expires_in: int = 3600) -> None:
        self.logins = 0
        self.valid_tokens: set[str] = set()
        self.token_status = token_status
        self.expires_in = expires_in
        self.last_login_body: bytes = b""

    def handler(self, request: httpx.Request) -> httpx.Response:
        request.read()
        if request.url.path in {"/auth/login", "/oauth/token"}:
            self.logins += 1
            self.last_login_body = request.content
            if self.token_status != 200:
                return httpx.Response(self.token_status)
            token = f"tok{self.logins}"
            self.valid_tokens.add(token)
            body = {
                "access_token": token,
                "expires_in": self.expires_in,
                "refresh_token": f"r{self.logins}",
            }
            return httpx.Response(200, json=body)
        auth = request.headers.get("Authorization", "")
        if auth.removeprefix("Bearer ") in self.valid_tokens:
            return httpx.Response(200, json={"ok": True})
        return httpx.Response(401)


def _client(handler, auth: httpx.Auth) -> httpx.Client:
    return httpx.Client(base_url=BASE_URL, transport=httpx.MockTransport(handler), auth=auth)


def test_no_auth_and_api_key_header_and_query() -> None:
    seen: list[httpx.Request] = []

    def handler(req: httpx.Request) -> httpx.Response:
        seen.append(req)
        return httpx.Response(200)

    _client(handler, NoAuth()).get("/a")
    _client(handler, ApiKeyAuth("k1", header="X-Key")).get("/b")
    _client(handler, ApiKeyAuth("k2", header=None, query="api_key")).get("/c")
    assert "Authorization" not in seen[0].headers
    assert seen[1].headers["X-Key"] == "k1"
    assert seen[2].url.params["api_key"] == "k2"
    with pytest.raises(AuthError):
        ApiKeyAuth("")


def test_bearer_token_sent_and_expired_token_fails_with_clear_message() -> None:
    seen: list[httpx.Request] = []

    def handler(req: httpx.Request) -> httpx.Response:
        seen.append(req)
        return httpx.Response(200)

    _client(handler, BearerAuth("abc")).get("/x")
    assert seen[0].headers["Authorization"] == "Bearer abc"
    expired = BearerAuth(_jwt(exp=1000), clock=lambda: 2000.0)
    with pytest.raises(TokenExpiredError, match=r"update it in your \.env"):
        _client(handler, expired).get("/x")
    with pytest.raises(AuthError):
        BearerAuth("")


def test_jwt_expiry_reads_exp_claim_and_ignores_non_jwt() -> None:
    assert jwt_expiry(_jwt(exp=1234)) == 1234.0
    assert jwt_expiry("opaque-token") is None
    assert jwt_expiry("a.!!!.c") is None


def test_token_endpoint_logs_in_once_and_reuses_cached_token() -> None:
    server, cache = FakeAuthServer(), TokenCache()
    auth = TokenEndpointAuth(BASE_URL, "/auth/login", "alice", "pw", cache)
    client = _client(server.handler, auth)
    assert client.get("/r").status_code == 200
    assert client.get("/r").status_code == 200
    assert server.logins == 1
    assert json.loads(server.last_login_body) == {"username": "alice", "password": "pw"}
    # A second client for the same identity shares the cache: still one login.
    _client(server.handler, TokenEndpointAuth(BASE_URL, "/auth/login", "alice", "pw", cache)).get(
        "/r"
    )
    assert server.logins == 1


def test_token_is_refetched_once_after_server_side_revocation() -> None:
    server, cache = FakeAuthServer(), TokenCache()
    client = _client(
        server.handler, TokenEndpointAuth(BASE_URL, "/auth/login", "alice", "pw", cache)
    )
    client.get("/r")
    server.valid_tokens.clear()  # server revokes the token
    assert client.get("/r").status_code == 200
    assert server.logins == 2


def test_expired_cached_token_is_refreshed_before_use() -> None:
    now = [1000.0]
    server, cache = FakeAuthServer(expires_in=60), TokenCache(clock=lambda: now[0])
    client = _client(server.handler, TokenEndpointAuth(BASE_URL, "/auth/login", "a", "b", cache))
    client.get("/r")
    now[0] += 45  # within the 30 s refresh skew of the 60 s lifetime
    client.get("/r")
    assert server.logins == 2


def test_token_endpoint_failure_raises_auth_error() -> None:
    server = FakeAuthServer(token_status=401)
    client = _client(
        server.handler, TokenEndpointAuth(BASE_URL, "/auth/login", "a", "bad", TokenCache())
    )
    with pytest.raises(AuthError, match="Could not obtain a token"):
        client.get("/r")


def test_token_response_without_access_token_is_rejected() -> None:
    def handler(req: httpx.Request) -> httpx.Response:
        return httpx.Response(200, json={"nope": 1})

    with pytest.raises(AuthError, match="access_token"):
        _client(handler, TokenEndpointAuth(BASE_URL, "/auth/login", "a", "b", TokenCache())).get(
            "/r"
        )


def test_oauth2_client_credentials_and_refresh_token_grant() -> None:
    server = FakeAuthServer()
    cache = TokenCache()
    auth = OAuth2Auth(
        BASE_URL, "https://api.example.test/oauth/token", "cid", "csecret", cache, scope="read"
    )
    client = _client(server.handler, auth)
    client.get("/r")
    first = parse_qs(server.last_login_body.decode())
    assert first["grant_type"] == ["client_credentials"]
    assert first["scope"] == ["read"]
    server.valid_tokens.clear()
    client.get("/r")
    second = parse_qs(server.last_login_body.decode())
    assert second["grant_type"] == ["refresh_token"]
    assert second["refresh_token"] == ["r1"]


def test_oauth2_password_grant_and_invalid_grant() -> None:
    auth = OAuth2Auth(
        BASE_URL,
        "/oauth/token",
        "c",
        "s",
        TokenCache(),
        grant_type="password",
        username="u",
        password="p",
    )
    form = parse_qs(auth.build_token_request(None).read().decode())
    assert form["grant_type"] == ["password"]
    assert form["username"] == ["u"]
    with pytest.raises(AuthError, match="grant_type"):
        OAuth2Auth(BASE_URL, "/t", "c", "s", TokenCache(), grant_type="implicit")


def test_refresh_token_rejection_falls_back_to_full_login() -> None:
    calls: list[str] = []

    def handler(req: httpx.Request) -> httpx.Response:
        req.read()
        if req.url.path == "/oauth/token":
            grant = parse_qs(req.content.decode())["grant_type"][0]
            calls.append(grant)
            if grant == "refresh_token":
                return httpx.Response(400)
            return httpx.Response(
                200, json={"access_token": f"t{len(calls)}", "refresh_token": "r"}
            )
        return httpx.Response(401 if len(calls) < 2 else 200)

    client = _client(handler, OAuth2Auth(BASE_URL, "/oauth/token", "c", "s", TokenCache()))
    assert client.get("/r").status_code == 200
    assert calls == ["client_credentials", "refresh_token", "client_credentials"]


def test_cookie_session_login_sets_cookie_and_csrf_header() -> None:
    seen: list[httpx.Request] = []

    def handler(req: httpx.Request) -> httpx.Response:
        seen.append(req)
        if req.url.path == "/login":
            return httpx.Response(
                200, headers=[("Set-Cookie", "sid=s1; Path=/"), ("Set-Cookie", "csrf=c1; Path=/")]
            )
        return httpx.Response(200)

    auth = CookieSessionAuth(BASE_URL, "/login", "u", "p", csrf_cookie="csrf")
    client = _client(handler, auth)
    client.get("/a")
    client.get("/b")
    resource_requests = [r for r in seen if r.url.path != "/login"]
    assert len(seen) == 3  # one login, two calls
    assert "sid=s1" in resource_requests[1].headers["Cookie"]
    assert resource_requests[1].headers["X-CSRF-Token"] == "c1"


def test_cookie_session_login_failure() -> None:
    client = _client(lambda r: httpx.Response(403), CookieSessionAuth(BASE_URL, "/login", "u", "p"))
    with pytest.raises(AuthError, match="Session login failed"):
        client.get("/a")


def test_hmac_signature_is_deterministic_and_verifiable() -> None:
    seen: list[httpx.Request] = []

    def handler(req: httpx.Request) -> httpx.Response:
        seen.append(req)
        return httpx.Response(200)

    auth = HmacAuth("key-1", "s3cret", clock=lambda: 1700000000.0)
    _client(handler, auth).post("/pay?x=1", json={"amount": 5})
    req = seen[0]
    expected = auth.sign("POST", "/pay?x=1", "1700000000", req.content)
    assert req.headers["X-Timestamp"] == "1700000000"
    assert req.headers["Authorization"] == f"HMAC key-1:{expected}"
    with pytest.raises(AuthError):
        HmacAuth("k", "")


def test_token_cache_validity_and_invalidation() -> None:
    cache = TokenCache(clock=lambda: 100.0)
    cache.put("k", CachedToken("t", expires_at=200.0))
    assert cache.get("k") is not None
    cache.put("k2", CachedToken("t", expires_at=120.0))  # inside the refresh skew
    assert cache.get("k2") is None
    cache.invalidate("k")
    assert cache.get("k") is None


@pytest.mark.parametrize(
    ("auth", "expected_type"),
    [
        (AuthConfig(type="none"), NoAuth),
        (AuthConfig(type="api_key", value="k"), ApiKeyAuth),
        (AuthConfig(type="basic", username="u", password="p"), httpx.BasicAuth),
        (AuthConfig(type="bearer", token="t", expires_at="9999999999"), BearerAuth),
        (
            AuthConfig(type="token_endpoint", token_url="/l", username="u", password="p"),
            TokenEndpointAuth,
        ),
        (
            AuthConfig(
                type="oauth2_client_credentials", token_url="/t", client_id="c", client_secret="s"
            ),
            OAuth2Auth,
        ),
        (
            AuthConfig(type="cookie_session", login_url="/l", username="u", password="p"),
            CookieSessionAuth,
        ),
        (AuthConfig(type="hmac", key_id="k", secret="s"), HmacAuth),
    ],
)
def test_factory_builds_each_strategy(auth: AuthConfig, expected_type: type) -> None:
    assert isinstance(build_auth(auth, make_config(), TokenCache()), expected_type)


def test_factory_errors_and_custom_registration() -> None:
    with pytest.raises(ConfigError, match="Unknown auth type 'magic'"):
        build_auth(AuthConfig(type="magic"), make_config(), TokenCache())
    with pytest.raises(ConfigError, match="missing required field"):
        build_auth(AuthConfig(type="bearer"), make_config(), TokenCache())
    register_auth("magic", lambda params, service, cache: NoAuth())
    assert isinstance(build_auth(AuthConfig(type="magic"), make_config(), TokenCache()), NoAuth)


def test_token_endpoint_supports_custom_field_names_and_extra_login_fields() -> None:
    """APIs such as DummyJSON return ``accessToken``/``refreshToken`` (camelCase) and
    accept extra login fields such as ``expiresInMins``."""
    token = _jwt(exp=9_999_999_999)
    seen: dict[str, object] = {}

    def handler(request: httpx.Request) -> httpx.Response:
        if request.url.path == "/auth/login":
            seen["body"] = json.loads(request.content)
            return httpx.Response(200, json={"accessToken": token, "refreshToken": "r-1"})
        ok = request.headers.get("Authorization") == f"Bearer {token}"
        return httpx.Response(200 if ok else 401)

    cache = TokenCache()
    auth = TokenEndpointAuth(
        BASE_URL,
        "/auth/login",
        "emily",
        "pw",
        cache,
        token_field="accessToken",
        refresh_token_field="refreshToken",
        extra_body={"expiresInMins": 30},
    )
    assert _client(handler, auth).get("/auth/products/1").status_code == 200
    assert seen["body"] == {"expiresInMins": 30, "username": "emily", "password": "pw"}
    cached = cache.get("login:/auth/login:emily")
    assert cached is not None
    assert cached.refresh_token == "r-1"
    assert cached.expires_at == 9_999_999_999.0  # no expires_in: taken from the JWT


def test_token_endpoint_names_the_missing_custom_field() -> None:
    def handler(request: httpx.Request) -> httpx.Response:
        return httpx.Response(200, json={"access_token": "x"})

    auth = TokenEndpointAuth(BASE_URL, "/login", "u", "p", TokenCache(), token_field="accessToken")
    with pytest.raises(AuthError, match="no 'accessToken'"):
        _client(handler, auth).get("/r")


def test_credentials_never_show_the_password() -> None:
    from apiframework.auth.credentials import Credentials  # noqa: PLC0415

    creds = Credentials("emily", "s3cret-value")
    assert creds.password == "s3cret-value"
    assert "s3cret-value" not in repr(creds)
    assert "s3cret-value" not in str(creds)
    assert "s3cret-value" not in repr((creds, [creds]))
    assert repr(creds) == "Credentials(username='emily', password='***MASKED***')"
