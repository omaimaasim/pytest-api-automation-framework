"""Pluggable auth strategies, implemented as ``httpx.Auth`` flows.

Every strategy is selected by ``auth.type`` in the environment config, so a new
API only needs config (and, for an unusual scheme, one new class registered in
:mod:`apiframework.auth.factory`).
"""

from __future__ import annotations

import base64
import hashlib
import hmac
import json
import threading
import time
from abc import abstractmethod
from collections.abc import Callable, Generator
from dataclasses import dataclass
from typing import Any

import httpx

from apiframework.core.errors import AuthError, TokenExpiredError

_EXPIRY_SKEW_S = 30.0  # refresh tokens a little before they really expire


# ------------------------------------------------------------------ token cache
@dataclass(frozen=True)
class CachedToken:
    value: str
    expires_at: float | None  # epoch seconds; None = unknown/never
    refresh_token: str | None = None

    def is_valid(self, now: float) -> bool:
        return self.expires_at is None or now < self.expires_at - _EXPIRY_SKEW_S


class TokenCache:
    """Process-wide token cache, so each identity logs in once per test run."""

    def __init__(self, clock: Callable[[], float] = time.time) -> None:
        self._tokens: dict[str, CachedToken] = {}
        self._lock = threading.Lock()
        self._clock = clock

    def get(self, key: str) -> CachedToken | None:
        with self._lock:
            token = self._tokens.get(key)
        return token if token and token.is_valid(self._clock()) else None

    def put(self, key: str, token: CachedToken) -> None:
        with self._lock:
            self._tokens[key] = token

    def invalidate(self, key: str) -> None:
        with self._lock:
            self._tokens.pop(key, None)

    def now(self) -> float:
        return self._clock()


# ------------------------------------------------------------------ simple schemes
class NoAuth(httpx.Auth):
    def auth_flow(self, request: httpx.Request) -> Generator[httpx.Request, httpx.Response]:
        yield request


class ApiKeyAuth(httpx.Auth):
    """API key in a header (default ``X-API-Key``) or a query parameter."""

    def __init__(
        self, value: str, header: str | None = "X-API-Key", query: str | None = None
    ) -> None:
        if not value:
            raise AuthError("API key value is empty; set it in .env / CI secrets")
        self._value, self._header, self._query = value, header, query

    def auth_flow(self, request: httpx.Request) -> Generator[httpx.Request, httpx.Response]:
        if self._query:
            request.url = request.url.copy_merge_params({self._query: self._value})
        else:
            request.headers[self._header or "X-API-Key"] = self._value
        yield request


class BearerAuth(httpx.Auth):
    """A static bearer token issued by hand. Fails with a clear message when it is
    known to be expired (from ``expires_at`` or the JWT ``exp`` claim) instead of
    letting every test fail with an unexplained 401."""

    def __init__(
        self,
        token: str,
        expires_at: float | None = None,
        clock: Callable[[], float] = time.time,
    ) -> None:
        if not token:
            raise AuthError("Bearer token is empty; set it in .env / CI secrets")
        self._token = token
        self._expires_at = expires_at if expires_at is not None else jwt_expiry(token)
        self._clock = clock

    def auth_flow(self, request: httpx.Request) -> Generator[httpx.Request, httpx.Response]:
        if self._expires_at is not None and self._clock() >= self._expires_at:
            raise TokenExpiredError(
                "The configured bearer token has expired. Generate a new token and update "
                "it in your .env file (local) or GitHub Secrets (CI)."
            )
        request.headers["Authorization"] = f"Bearer {self._token}"
        yield request


def jwt_expiry(token: str) -> float | None:
    """Read the ``exp`` claim of a JWT without verifying it (expiry check only)."""
    parts = token.split(".")
    if len(parts) != 3:
        return None
    payload = parts[1] + "=" * (-len(parts[1]) % 4)
    try:
        claims = json.loads(base64.urlsafe_b64decode(payload))
    except ValueError:
        return None
    exp = claims.get("exp") if isinstance(claims, dict) else None
    return float(exp) if isinstance(exp, int | float) else None


# ------------------------------------------------------------------ token-fetching schemes
class _TokenFetchingAuth(httpx.Auth):
    """Fetch a token on first use, cache it, refresh it when expired, and retry
    exactly once on a 401 (token revoked server-side)."""

    requires_response_body = True

    def __init__(
        self,
        base_url: str,
        token_url: str,
        cache: TokenCache,
        cache_key: str,
        header: str = "Authorization",
        scheme: str = "Bearer",
        token_field: str = "access_token",  # noqa: S107 - a field name, not a secret
        refresh_token_field: str = "refresh_token",  # noqa: S107
    ) -> None:
        self._token_field = token_field
        self._refresh_token_field = refresh_token_field
        self._token_url = (
            token_url
            if token_url.startswith("http")
            else base_url.rstrip("/") + "/" + token_url.lstrip("/")
        )
        self._cache = cache
        self._cache_key = cache_key
        self._header = header
        self._scheme = scheme

    @abstractmethod
    def build_token_request(self, refresh_token: str | None) -> httpx.Request: ...

    def token_from_response(self, response: httpx.Response) -> CachedToken:
        try:
            data = response.json()
            token = str(data[self._token_field])
        except (ValueError, KeyError, TypeError) as exc:
            raise AuthError(
                f"Token response has no '{self._token_field}': HTTP {response.status_code}"
            ) from exc
        expires_in = data.get("expires_in")
        expires_at = (
            self._cache.now() + float(expires_in)
            if isinstance(expires_in, int | float)
            else jwt_expiry(token)
        )
        refresh = data.get(self._refresh_token_field)
        return CachedToken(token, expires_at, str(refresh) if refresh else None)

    def auth_flow(self, request: httpx.Request) -> Generator[httpx.Request, httpx.Response]:
        token = self._cache.get(self._cache_key)
        if token is None:
            token = yield from self._fetch(None)
        self._apply(request, token.value)
        response = yield request
        if response.status_code == 401:
            self._cache.invalidate(self._cache_key)
            token = yield from self._fetch(token.refresh_token)
            self._apply(request, token.value)
            yield request

    def _fetch(
        self, refresh_token: str | None
    ) -> Generator[httpx.Request, httpx.Response, CachedToken]:
        response = yield self.build_token_request(refresh_token)
        if response.status_code >= 400 and refresh_token is not None:
            # refresh token rejected: fall back to a full login
            response = yield self.build_token_request(None)
        if response.status_code >= 400:
            raise AuthError(
                f"Could not obtain a token from {self._token_url}: HTTP {response.status_code}. "
                "Check the credentials in .env / CI secrets."
            )
        token = self.token_from_response(response)
        self._cache.put(self._cache_key, token)
        return token

    def _apply(self, request: httpx.Request, token: str) -> None:
        request.headers[self._header] = f"{self._scheme} {token}".strip()


class TokenEndpointAuth(_TokenFetchingAuth):
    """Login API that takes a JSON username/password and returns ``access_token``."""

    def __init__(
        self,
        base_url: str,
        token_url: str,
        username: str,
        password: str,
        cache: TokenCache,
        username_field: str = "username",
        password_field: str = "password",  # noqa: S107 - a field name, not a secret
        extra_body: dict[str, Any] | None = None,
        **kwargs: Any,
    ) -> None:
        super().__init__(
            base_url, token_url, cache, cache_key=f"login:{token_url}:{username}", **kwargs
        )
        # extra_body: additional login fields, e.g. a token lifetime ({"expiresInMins": 30}).
        self._payload = {**(extra_body or {}), username_field: username, password_field: password}

    def build_token_request(self, refresh_token: str | None) -> httpx.Request:
        return httpx.Request("POST", self._token_url, json=self._payload)


class OAuth2Auth(_TokenFetchingAuth):
    """OAuth2 token endpoint: ``client_credentials`` or ``password`` grant, with
    ``refresh_token`` support when the server returns one."""

    def __init__(
        self,
        base_url: str,
        token_url: str,
        client_id: str,
        client_secret: str,
        cache: TokenCache,
        grant_type: str = "client_credentials",
        scope: str | None = None,
        username: str | None = None,
        password: str | None = None,
        **kwargs: Any,
    ) -> None:
        if grant_type not in {"client_credentials", "password"}:
            raise AuthError(f"Unsupported OAuth2 grant_type '{grant_type}'")
        super().__init__(
            base_url,
            token_url,
            cache,
            cache_key=f"oauth2:{token_url}:{client_id}:{username}",
            **kwargs,
        )
        self._client_id, self._client_secret = client_id, client_secret
        self._grant_type, self._scope = grant_type, scope
        self._username, self._password = username, password

    def build_token_request(self, refresh_token: str | None) -> httpx.Request:
        form: dict[str, str] = {"client_id": self._client_id, "client_secret": self._client_secret}
        if refresh_token:
            form.update(grant_type="refresh_token", refresh_token=refresh_token)
        else:
            form["grant_type"] = self._grant_type
            if self._grant_type == "password":
                form.update(username=self._username or "", password=self._password or "")
        if self._scope:
            form["scope"] = self._scope
        return httpx.Request("POST", self._token_url, data=form)


class CookieSessionAuth(httpx.Auth):
    """Form/JSON login that sets a session cookie, with optional CSRF header taken
    from a cookie (double-submit pattern)."""

    requires_response_body = True

    def __init__(
        self,
        base_url: str,
        login_url: str,
        username: str,
        password: str,
        csrf_cookie: str | None = None,
        csrf_header: str = "X-CSRF-Token",
    ) -> None:
        self._login_url = (
            login_url
            if login_url.startswith("http")
            else base_url.rstrip("/") + "/" + login_url.lstrip("/")
        )
        self._credentials = {"username": username, "password": password}
        self._csrf_cookie, self._csrf_header = csrf_cookie, csrf_header
        self._cookies: httpx.Cookies | None = None
        self._lock = threading.Lock()

    def auth_flow(self, request: httpx.Request) -> Generator[httpx.Request, httpx.Response]:
        if self._cookies is None:
            login = yield httpx.Request("POST", self._login_url, json=self._credentials)
            if login.status_code >= 400:
                raise AuthError(f"Session login failed: HTTP {login.status_code}")
            cookies = httpx.Cookies()
            cookies.extract_cookies(login)
            with self._lock:
                self._cookies = cookies
        cookies = self._cookies
        if cookies is None:  # pragma: no cover - set just above
            raise AuthError("Session cookies are missing after login")
        cookies.set_cookie_header(request)
        if self._csrf_cookie:
            csrf = cookies.get(self._csrf_cookie)
            if csrf:
                request.headers[self._csrf_header] = csrf
        yield request


class HmacAuth(httpx.Auth):
    """Signed requests: HMAC over method, path+query, timestamp and body hash.

    Header format: ``Authorization: HMAC <key_id>:<hex signature>`` and
    ``X-Timestamp: <epoch seconds>``. Adjust ``canonical()`` for a specific API.
    """

    requires_request_body = True

    def __init__(
        self,
        key_id: str,
        secret: str,
        algorithm: str = "sha256",
        clock: Callable[[], float] = time.time,
    ) -> None:
        if not secret:
            raise AuthError("HMAC secret is empty; set it in .env / CI secrets")
        self._key_id, self._secret = key_id, secret.encode("utf-8")
        self._algorithm, self._clock = algorithm, clock

    @staticmethod
    def canonical(method: str, path_qs: str, timestamp: str, body: bytes) -> bytes:
        body_hash = hashlib.sha256(body).hexdigest()
        return "\n".join([method.upper(), path_qs, timestamp, body_hash]).encode("utf-8")

    def sign(self, method: str, path_qs: str, timestamp: str, body: bytes) -> str:
        message = self.canonical(method, path_qs, timestamp, body)
        return hmac.new(self._secret, message, self._algorithm).hexdigest()

    def auth_flow(self, request: httpx.Request) -> Generator[httpx.Request, httpx.Response]:
        timestamp = str(int(self._clock()))
        path_qs = request.url.raw_path.decode("ascii")
        signature = self.sign(request.method, path_qs, timestamp, request.content)
        request.headers["X-Timestamp"] = timestamp
        request.headers["Authorization"] = f"HMAC {self._key_id}:{signature}"
        yield request
