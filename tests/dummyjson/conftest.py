"""Fixtures for the DummyJSON suite (run with ``ENV=dummyjson``).

DummyJSON is a shared public API: the catalogue is read once per worker
(``catalogue``) and reused, requests are throttled by the service config, and
writes are simulated by the server, so nothing needs cleaning up.
"""

from __future__ import annotations

import os
from typing import Any

import pytest

from apiframework.core.factory import ClientFactory
from apis.dummyjson.services import AuthApi, ProductsApi, ProtectedProductsApi

SERVICE = "dummyjson"
USER_ROLE = "emily"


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
def credentials() -> tuple[str, str]:
    """The demo user's login. The password comes only from .env / CI secrets."""
    username = os.environ.get("DUMMYJSON_USERNAME", "emilys")
    password = os.environ.get("DUMMYJSON_PASSWORD", "")
    if not password:
        message = "DUMMYJSON_PASSWORD is not set (add it to .env, or the GitHub secret in CI)"
        if os.environ.get("CI"):
            pytest.fail(message)  # a missing secret must not silently skip auth coverage
        pytest.skip(message)
    return username, password


@pytest.fixture(scope="session")
def auth_api(clients: ClientFactory) -> AuthApi:
    return AuthApi(clients.rest(SERVICE, "anonymous"))


@pytest.fixture(scope="session")
def session_tokens(auth_api: AuthApi, credentials: tuple[str, str]) -> dict[str, str]:
    """One login per worker: ``accessToken`` and ``refreshToken``."""
    response = auth_api.login(*credentials, expires_in_mins=30)
    assert response.status_code == 200, response
    body = response.json()
    return {"access": body["accessToken"], "refresh": body["refreshToken"]}


@pytest.fixture(scope="session")
def protected_products_api(
    clients: ClientFactory, credentials: tuple[str, str]
) -> ProtectedProductsApi:
    """``/auth/products`` with a token obtained and refreshed by the framework."""
    return ProtectedProductsApi(clients.rest(SERVICE, USER_ROLE))


@pytest.fixture(scope="session")
def anon_protected_products_api(clients: ClientFactory) -> ProtectedProductsApi:
    return ProtectedProductsApi(clients.rest(SERVICE, "anonymous"))


@pytest.fixture(scope="session")
def sla_ms(clients: ClientFactory) -> int:
    return clients.environment.service(SERVICE).response_time_sla_ms
