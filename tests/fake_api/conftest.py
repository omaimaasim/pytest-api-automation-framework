"""Fixtures for the fake API suite.

The fake API is started once per pytest worker (so parallel runs never share
state) before any client is built. Service objects are exposed per identity:
``users_api`` (alice), ``other_users_api`` (bob), ``admin_users_api``,
``anon_users_api`` (no auth) and ``key_users_api`` (read-only API key).
"""

from __future__ import annotations

import os
from collections.abc import Callable, Iterator
from pathlib import Path
from typing import Any

import pytest

from apiframework.assertions.expect import register_schema_dir
from apiframework.core.factory import ClientFactory
from apiframework.data.cleanup import CleanupRegistry
from apiframework.data.factory import DataContext
from apis.fake_api.models import NewUser, User
from apis.fake_api.services import AuthApi, FilesApi, OrdersApi, ReportsApi, ResilienceApi, UsersApi
from tests.fake_api.app.server import FakeApiServer

SERVICE = "fake_api"
SCHEMAS = Path(__file__).resolve().parents[2] / "apis" / "fake_api" / "schemas"


def pytest_collection_modifyitems(items: list[pytest.Item]) -> None:
    for item in items:
        if "tests/fake_api/" in item.nodeid:
            item.add_marker(pytest.mark.fake_api)
            item.add_marker(pytest.mark.requires_service(SERVICE))


@pytest.fixture(scope="session", autouse=True)
def fake_api_server() -> Iterator[FakeApiServer]:
    with FakeApiServer() as server:
        os.environ["FAKE_API_URL"] = server.url
        register_schema_dir(SCHEMAS)
        yield server


# ------------------------------------------------------------------ service objects per identity
@pytest.fixture(scope="session")
def auth_api(clients: ClientFactory) -> AuthApi:
    return AuthApi(clients.rest(SERVICE, "anonymous"))


@pytest.fixture(scope="session")
def users_api(clients: ClientFactory) -> UsersApi:
    return UsersApi(clients.rest(SERVICE, "user"))


@pytest.fixture(scope="session")
def other_users_api(clients: ClientFactory) -> UsersApi:
    return UsersApi(clients.rest(SERVICE, "other_user"))


@pytest.fixture(scope="session")
def admin_users_api(clients: ClientFactory) -> UsersApi:
    return UsersApi(clients.rest(SERVICE, "admin"))


@pytest.fixture(scope="session")
def anon_users_api(clients: ClientFactory) -> UsersApi:
    return UsersApi(clients.rest(SERVICE, "anonymous"))


@pytest.fixture(scope="session")
def key_users_api(clients: ClientFactory) -> UsersApi:
    return UsersApi(clients.rest(SERVICE, "api_key_client"))


@pytest.fixture(scope="session")
def orders_api(clients: ClientFactory) -> OrdersApi:
    return OrdersApi(clients.rest(SERVICE, "user"))


@pytest.fixture(scope="session")
def other_orders_api(clients: ClientFactory) -> OrdersApi:
    return OrdersApi(clients.rest(SERVICE, "other_user"))


@pytest.fixture(scope="session")
def reports_api(clients: ClientFactory) -> ReportsApi:
    return ReportsApi(clients.rest(SERVICE, "user"))


@pytest.fixture(scope="session")
def files_api(clients: ClientFactory) -> FilesApi:
    return FilesApi(clients.rest(SERVICE, "user"))


@pytest.fixture(scope="session")
def resilience_api(clients: ClientFactory) -> ResilienceApi:
    return ResilienceApi(clients.rest(SERVICE, "user"))


@pytest.fixture(scope="session")
def sla_ms(clients: ClientFactory) -> int:
    return clients.environment.service(SERVICE).response_time_sla_ms


# ------------------------------------------------------------------ test data + automatic cleanup
@pytest.fixture
def new_user(data: DataContext) -> Callable[..., NewUser]:
    """Builder for a valid, unique user payload; override any field."""

    def _build(**overrides: Any) -> NewUser:
        values: dict[str, Any] = {
            "name": data.faker.name()[:50],
            "email": data.unique_email(),
            "age": data.faker.random_int(18, 90),
        }
        values.update(overrides)
        return NewUser(**values)

    return _build


@pytest.fixture
def create_user(
    users_api: UsersApi, new_user: Callable[..., NewUser], cleanup: CleanupRegistry
) -> Callable[..., User]:
    """Create a user through the API (as alice) and delete it after the test."""

    def _create(api: UsersApi | None = None, **overrides: Any) -> User:
        client_api = api or users_api
        response = client_api.create(new_user(**overrides))
        assert response.status_code == 201, f"setup failed: {response} {response.text}"
        user = User.model_validate(response.json())
        cleanup.add(f"user {user.id}", lambda: _delete_user(client_api, user.id))
        return user

    return _create


def _delete_user(api: UsersApi, user_id: int) -> None:
    status = api.delete(user_id).status_code
    if status not in {204, 404}:  # 404: the test already deleted it
        raise AssertionError(f"Could not delete user {user_id}: HTTP {status}")


@pytest.fixture
def order_items() -> list[dict[str, Any]]:
    return [
        {"sku": "BOOK-001", "quantity": 2, "unit_price": "12.50"},
        {"sku": "PEN-042", "quantity": 3, "unit_price": "1.99"},
    ]
