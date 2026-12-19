"""Chained workflows across users -> orders -> payments, business rules,
and negative workflows (invalid state transitions)."""

from __future__ import annotations

from pathlib import Path
from typing import Any

import pytest

from apiframework.assertions.expect import expect
from apiframework.data.cleanup import CleanupRegistry
from apiframework.data.factory import load_data
from apiframework.workflows.context import ScenarioContext, Workflow
from apis.fake_api.models import Order, Payment, User
from apis.fake_api.services import OrdersApi

pytestmark = [pytest.mark.regression, pytest.mark.workflow]

ORDER_TOTALS = load_data(Path(__file__).parent / "data" / "order_totals.yaml")


@pytest.fixture
def place_order(orders_api: OrdersApi, cleanup: CleanupRegistry):
    """Create an order and make sure it is cancelled (if still open) after the test."""

    def _place(user_id: int, items: list[dict[str, Any]], currency: str = "USD") -> Order:
        response = orders_api.create(user_id, items, currency)
        assert response.status_code == 201, f"setup failed: {response} {response.text}"
        order = Order.model_validate(response.json())
        cleanup.add(f"order {order.id}", lambda: orders_api.cancel(order.id))
        return order

    return _place


@pytest.mark.smoke
@pytest.mark.tc("WF-001")
def test_checkout_workflow_user_order_payment(
    users_api, orders_api, new_user, order_items, cleanup
) -> None:
    def create_user(ctx: ScenarioContext) -> None:
        user = expect(users_api.create(new_user())).status(201).model(User)
        cleanup.add(f"user {user.id}", lambda: users_api.delete(user.id))
        ctx.set("user_id", user.id)

    def create_order(ctx: ScenarioContext) -> None:
        response = orders_api.create(ctx.require("user_id"), order_items)
        order = expect(response).status(201).schema("order.json").model(Order)
        assert order.status == "created"
        assert order.user_id == ctx.require("user_id")
        cleanup.add(f"order {order.id}", lambda: orders_api.cancel(order.id))
        ctx.set("order", order)

    def verify_total(ctx: ScenarioContext) -> None:
        # 2 x 12.50 + 3 x 1.99 = 30.97
        assert ctx.require("order").total == "30.97"

    def pay(ctx: ScenarioContext) -> None:
        order = ctx.require("order")
        payment = expect(orders_api.pay(order.id)).status(201).schema("payment.json").model(Payment)
        assert (payment.order_id, payment.amount, payment.currency) == (
            order.id,
            order.total,
            "USD",
        )
        ctx.set("payment", payment)

    def verify_paid(ctx: ScenarioContext) -> None:
        expect(orders_api.get(ctx.require("order").id)).status(200).json_path(
            "status", equals="paid"
        )

    (
        Workflow("checkout")
        .step("create user", create_user)
        .step("create order for that user", create_order)
        .step("verify the calculated total", verify_total)
        .step("pay the order", pay)
        .step("order status becomes paid", verify_paid)
        .run()
    )


@pytest.mark.tc("BR-ORD-01")
@pytest.mark.parametrize("case", ORDER_TOTALS, ids=[c["id"] for c in ORDER_TOTALS])
def test_order_total_is_sum_of_quantity_times_unit_price(create_user, place_order, case) -> None:
    order = place_order(create_user().id, case["items"])

    assert order.total == case["total"]


@pytest.mark.tc("BR-ORD-02")
@pytest.mark.parametrize("currency", ["USD", "EUR", "PKR"])
def test_order_keeps_the_requested_currency(
    create_user, place_order, order_items, currency
) -> None:
    assert place_order(create_user().id, order_items, currency).currency == currency


@pytest.mark.negative
@pytest.mark.tc("WF-N01")
def test_cancelled_order_cannot_be_paid(orders_api, create_user, place_order, order_items) -> None:
    order = place_order(create_user().id, order_items)
    expect(orders_api.cancel(order.id)).status(200).json_path("status", equals="cancelled")

    expect(orders_api.pay(order.id)).status(409).json_path("error.code", equals="invalid_state")


@pytest.mark.negative
@pytest.mark.tc("WF-N02")
def test_paid_order_cannot_be_cancelled_or_paid_twice(
    orders_api, create_user, place_order, order_items
) -> None:
    order = place_order(create_user().id, order_items)
    expect(orders_api.pay(order.id)).status(201)

    expect(orders_api.cancel(order.id)).status(409)
    expect(orders_api.pay(order.id)).status(409)
    expect(orders_api.get(order.id)).json_path("status", equals="paid")


@pytest.mark.tc("WF-003")
def test_retrying_a_payment_with_the_same_idempotency_key_does_not_charge_twice(
    orders_api, create_user, place_order, order_items, data
) -> None:
    order = place_order(create_user().id, order_items)
    key = data.unique("idem")

    first = expect(orders_api.pay(order.id, idempotency_key=key)).status(201).model(Payment)
    retry = expect(orders_api.pay(order.id, idempotency_key=key)).ok().model(Payment)

    assert retry.payment_id == first.payment_id


@pytest.mark.negative
@pytest.mark.tc("BR-PAY-01")
def test_payment_above_the_single_payment_limit_is_declined(
    orders_api, create_user, place_order
) -> None:
    order = place_order(
        create_user().id, [{"sku": "GOLD-1", "quantity": 2, "unit_price": "5000.01"}]
    )

    expect(orders_api.pay(order.id)).status(402).json_path("error.code", equals="payment_declined")
    expect(orders_api.get(order.id)).json_path("status", equals="created")


@pytest.mark.negative
@pytest.mark.tc("WF-N03")
def test_order_for_another_users_customer_is_rejected(
    other_orders_api, create_user, order_items
) -> None:
    alices_user = create_user()

    expect(other_orders_api.create(alices_user.id, order_items)).status(422).json_path(
        "error.code", equals="unknown_user"
    )


@pytest.mark.negative
@pytest.mark.tc("WF-N04")
def test_user_with_an_open_order_cannot_be_deleted(
    users_api, create_user, place_order, order_items
) -> None:
    user = create_user()
    place_order(user.id, order_items)

    expect(users_api.delete(user.id)).status(409).json_path("error.code", equals="has_open_orders")


@pytest.mark.negative
@pytest.mark.tc("WF-N05")
@pytest.mark.parametrize(
    "items",
    [
        [],
        [{"sku": "ABC-1", "quantity": 0, "unit_price": "1.00"}],
        [{"sku": "ABC-1", "quantity": 101, "unit_price": "1.00"}],
        [{"sku": "ABC-1", "quantity": 1, "unit_price": "0"}],
        [{"sku": "ABC-1", "quantity": 1, "unit_price": "1.001"}],
        [{"sku": "bad sku!", "quantity": 1, "unit_price": "1.00"}],
    ],
    ids=[
        "no-items",
        "zero-quantity",
        "quantity-over-max",
        "zero-price",
        "three-decimals",
        "invalid-sku",
    ],
)
def test_invalid_order_lines_are_rejected(orders_api, create_user, items) -> None:
    expect(orders_api.create(create_user().id, items)).status(422).schema("error.json")


@pytest.mark.negative
@pytest.mark.tc("WF-N06")
def test_deleted_user_cannot_receive_new_orders(
    users_api, orders_api, create_user, order_items
) -> None:
    user = create_user()
    expect(users_api.delete(user.id)).status(204)

    expect(orders_api.create(user.id, order_items)).status(422)
