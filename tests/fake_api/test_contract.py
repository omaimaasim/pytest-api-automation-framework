"""Contract tests: every response shape is validated against its JSON schema,
including error responses. A field added, removed or retyped fails here first."""

from __future__ import annotations

import pytest

from apiframework.assertions.expect import expect

pytestmark = [pytest.mark.regression, pytest.mark.contract]


@pytest.mark.smoke
@pytest.mark.tc("CON-001")
def test_success_responses_match_their_schemas(
    users_api, orders_api, create_user, order_items, cleanup
) -> None:
    user = create_user()
    order = orders_api.create(user.id, order_items)
    cleanup.add("order", lambda: orders_api.cancel(order.json()["id"]))

    expect(users_api.get(user.id)).status(200).schema("user.json")
    expect(users_api.list()).status(200).schema("user_page.json")
    expect(order).status(201).schema("order.json")
    expect(orders_api.pay(order.json()["id"])).status(201).schema("payment.json")


@pytest.mark.tc("CON-002")
def test_every_error_status_uses_the_common_error_schema(
    users_api, anon_users_api, create_user, new_user
) -> None:
    existing = create_user()
    error_responses = {
        400: users_api.client.post(
            "/users", content=b"{", headers={"Content-Type": "application/json"}
        ),
        401: anon_users_api.list(),
        403: users_api.create(new_user(role="admin")),
        404: users_api.get(999_999),
        405: users_api.client.delete("/users"),
        409: users_api.create(new_user(email=existing.email)),
        415: users_api.client.post("/users", content=b"x", headers={"Content-Type": "text/plain"}),
        422: users_api.create({"name": "x"}),
    }
    for status, response in error_responses.items():
        expect(response).status(status).schema("error.json")
