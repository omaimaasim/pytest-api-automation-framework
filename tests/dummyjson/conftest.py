"""Fixtures for the DummyJSON suite (run with ``ENV=dummyjson``).

DummyJSON is a shared public API: the catalogue is read once per worker
(``catalogue``) and reused, requests are throttled by the service config, and
writes are simulated by the server, so nothing needs cleaning up.

Login: DummyJSON publishes its demo users, passwords included, through its own
``/users`` API. The suite looks the demo user up there at the start of a run, so
no password is stored anywhere. ``DUMMYJSON_PASSWORD``, if set, takes priority.
"""

from __future__ import annotations

import os
from collections.abc import Iterator
from typing import Any

import pytest

from apiframework.auth.credentials import Credentials
from apiframework.auth.strategies import TokenCache, TokenEndpointAuth
from apiframework.core.client import HttpClient
from apiframework.core.factory import ClientFactory
from apis.dummyjson.services import AuthApi, ProductsApi, ProtectedProductsApi

SERVICE = "dummyjson"


def pytest_collection_modifyitems(items: list[pytest.Item]) -> None:
    for item in items:
        if "tests/dummyjson/" in item.nodeid:
            item.add_marker(pytest.mark.dummyjson)
            item.add_marker(pytest.mark.requires_service(SERVICE))


@pytest.fixture(scope="session")
def products_api(clients: ClientFactory) -> ProductsApi:
    return ProductsApi(clients.rest(SERVICE))


@pytest.fixture(scope="session")
def catalogue(products_api: ProductsApi) -> list[dict[str, Any]]:
    """Every product, fetched once (``limit=0`` returns all)."""
    response = products_api.list(limit=0)
    assert response.status_code == 200, response
    products: list[dict[str, Any]] = response.json()["products"]
    return products


@pytest.fixture(scope="session")
def category_slugs(products_api: ProductsApi) -> list[str]:
    response = products_api.category_list()
    assert response.status_code == 200, response
    slugs: list[str] = response.json()
    return slugs


@pytest.fixture(scope="session")
def credentials(clients: ClientFactory) -> Credentials:
    """The demo user's login: from DUMMYJSON_PASSWORD if set, otherwise looked up
    in DummyJSON's public demo-user API (never written to files or logs)."""
    username = os.environ.get("DUMMYJSON_USERNAME", "emilys")
    password = os.environ.get("DUMMYJSON_PASSWORD", "")
    if password:
        return Credentials(username, password)
    users = clients.rest(SERVICE, "anonymous")
    response = users.get(
        "/users/filter",
        params={"key": "username", "value": username, "select": "username,password"},
    )
    found = response.json().get("users", []) if response.status_code == 200 else []
    if not found or not found[0].get("password"):
        pytest.fail(
            f"Demo user {username!r} not found in DummyJSON's /users API "
            f"(HTTP {response.status_code}); set DUMMYJSON_PASSWORD to override."
        )
    return Credentials(username, str(found[0]["password"]))


@pytest.fixture(scope="session")
def auth_api(clients: ClientFactory) -> AuthApi:
    return AuthApi(clients.rest(SERVICE, "anonymous"))


@pytest.fixture(scope="session")
def session_tokens(auth_api: AuthApi, credentials: Credentials) -> dict[str, str]:
    """One login per worker: ``accessToken`` and ``refreshToken``."""
    response = auth_api.login(credentials.username, credentials.password, expires_in_mins=30)
    assert response.status_code == 200, response
    body = response.json()
    return {"access": body["accessToken"], "refresh": body["refreshToken"]}


@pytest.fixture(scope="session")
def protected_products_api(
    clients: ClientFactory, credentials: Credentials
) -> Iterator[ProtectedProductsApi]:
    """``/auth/products`` with a token the framework obtains, caches and refreshes."""
    config = clients.environment.service(SERVICE)
    auth = TokenEndpointAuth(
        config.base_url,
        "/auth/login",
        credentials.username,
        credentials.password,
        TokenCache(),
        token_field="accessToken",
        refresh_token_field="refreshToken",
        extra_body={"expiresInMins": 30},
    )
    client = HttpClient(config, auth=auth)
    yield ProtectedProductsApi(client)
    client.close()


@pytest.fixture
def anon_protected_products_api(clients: ClientFactory) -> Iterator[ProtectedProductsApi]:
    """A fresh client with an empty cookie jar: DummyJSON's login also sets the
    token as a cookie, which would otherwise authenticate "anonymous" requests."""
    client = HttpClient(clients.environment.service(SERVICE))
    yield ProtectedProductsApi(client)
    client.close()


@pytest.fixture(scope="session")
def sla_ms(clients: ClientFactory) -> int:
    return clients.environment.service(SERVICE).response_time_sla_ms
