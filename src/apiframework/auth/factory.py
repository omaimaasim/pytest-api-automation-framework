"""Build an auth strategy from config. Register new schemes with :func:`register_auth`."""

from __future__ import annotations

from collections.abc import Callable
from typing import Any

import httpx

from apiframework.auth.strategies import (
    ApiKeyAuth,
    BearerAuth,
    CookieSessionAuth,
    HmacAuth,
    NoAuth,
    OAuth2Auth,
    TokenCache,
    TokenEndpointAuth,
)
from apiframework.config.settings import AuthConfig, ServiceConfig
from apiframework.core.errors import ConfigError

AuthBuilder = Callable[[dict[str, Any], ServiceConfig, TokenCache], httpx.Auth]


def _require(params: dict[str, Any], *names: str) -> None:
    missing = [n for n in names if not params.get(n)]
    if missing:
        raise ConfigError(f"Auth config is missing required field(s): {', '.join(missing)}")


def _no_auth(params: dict[str, Any], service: ServiceConfig, cache: TokenCache) -> httpx.Auth:
    return NoAuth()


def _api_key(params: dict[str, Any], service: ServiceConfig, cache: TokenCache) -> httpx.Auth:
    _require(params, "value")
    return ApiKeyAuth(
        params["value"], header=params.get("header", "X-API-Key"), query=params.get("query")
    )


def _basic(params: dict[str, Any], service: ServiceConfig, cache: TokenCache) -> httpx.Auth:
    _require(params, "username", "password")
    return httpx.BasicAuth(params["username"], params["password"])


def _bearer(params: dict[str, Any], service: ServiceConfig, cache: TokenCache) -> httpx.Auth:
    _require(params, "token")
    expires_at = params.get("expires_at")
    return BearerAuth(params["token"], expires_at=float(expires_at) if expires_at else None)


def _token_endpoint(
    params: dict[str, Any], service: ServiceConfig, cache: TokenCache
) -> httpx.Auth:
    _require(params, "token_url", "username", "password")
    return TokenEndpointAuth(base_url=service.base_url, cache=cache, **params)


def _oauth2(params: dict[str, Any], service: ServiceConfig, cache: TokenCache) -> httpx.Auth:
    _require(params, "token_url", "client_id", "client_secret")
    return OAuth2Auth(base_url=service.base_url, cache=cache, **params)


def _cookie_session(
    params: dict[str, Any], service: ServiceConfig, cache: TokenCache
) -> httpx.Auth:
    _require(params, "login_url", "username", "password")
    return CookieSessionAuth(base_url=service.base_url, **params)


def _hmac(params: dict[str, Any], service: ServiceConfig, cache: TokenCache) -> httpx.Auth:
    _require(params, "key_id", "secret")
    return HmacAuth(params["key_id"], params["secret"], algorithm=params.get("algorithm", "sha256"))


_REGISTRY: dict[str, AuthBuilder] = {
    "none": _no_auth,
    "api_key": _api_key,
    "basic": _basic,
    "bearer": _bearer,
    "token_endpoint": _token_endpoint,
    "oauth2": _oauth2,
    "oauth2_client_credentials": _oauth2,
    "cookie_session": _cookie_session,
    "hmac": _hmac,
}


def register_auth(type_name: str, builder: AuthBuilder) -> None:
    """Add a custom auth scheme, usable as ``auth.type: <type_name>`` in config."""
    _REGISTRY[type_name] = builder


def build_auth(auth: AuthConfig, service: ServiceConfig, cache: TokenCache) -> httpx.Auth:
    try:
        builder = _REGISTRY[auth.type]
    except KeyError:
        known = ", ".join(sorted(_REGISTRY))
        raise ConfigError(f"Unknown auth type '{auth.type}'. Known types: {known}") from None
    return builder(auth.params, service, cache)
