"""Defects found while onboarding DummyJSON (docs/ONBOARDING_DUMMYJSON_PRODUCTS.md).

Each test states the expected behaviour and is a strict ``xfail`` while the bug
exists. If DummyJSON fixes one, its test passes, strict mode turns the run red,
and the marker is removed: a fixed bug is never forgotten.
"""

from __future__ import annotations

from collections import defaultdict
from typing import Any

import pytest

from apiframework.assertions.expect import expect
from apiframework.auth.credentials import Credentials
from apis.dummyjson.models import Product
from apis.dummyjson.services import AuthApi, ProductsApi

pytestmark = [pytest.mark.regression, pytest.mark.negative]


@pytest.mark.tc("DJ-BUG-001")
@pytest.mark.xfail(
    strict=True, reason="BUG: DJ-001 POST /products/add accepts an empty product (201)"
)
def test_add_rejects_a_product_without_a_title(products_api: ProductsApi) -> None:
    expect(products_api.add({})).status(400)


@pytest.mark.tc("DJ-BUG-002")
@pytest.mark.xfail(strict=True, reason="BUG: DJ-002 POST /products/add accepts a text price (201)")
def test_add_rejects_a_non_numeric_price(products_api: ProductsApi) -> None:
    expect(products_api.add({"title": "Pen", "price": "not-a-number"})).status(400)


@pytest.mark.tc("DJ-BUG-003")
@pytest.mark.xfail(
    strict=True, reason="BUG: DJ-003 PATCH /products/{id} accepts a negative price (200)"
)
def test_update_rejects_a_negative_price(products_api: ProductsApi) -> None:
    expect(products_api.update(1, {"price": -5})).status(400)


@pytest.mark.auth
@pytest.mark.tc("DJ-BUG-004")
@pytest.mark.xfail(strict=True, reason="BUG: DJ-004 wrong password returns 400 instead of 401")
def test_login_with_a_wrong_password_returns_401(
    auth_api: AuthApi, credentials: Credentials
) -> None:
    username = credentials.username
    expect(auth_api.login(username, "definitely-wrong")).status(401)


@pytest.mark.tc("DJ-BUG-005")
@pytest.mark.xfail(
    strict=True, reason="BUG: DJ-005 unknown category returns 200 with an empty list"
)
def test_unknown_category_returns_404(products_api: ProductsApi) -> None:
    expect(products_api.by_category("no-such-category")).status(404)


@pytest.mark.tc("DJ-BUG-006")
@pytest.mark.xfail(strict=True, reason="BUG: DJ-006 unknown sortBy field is silently ignored (200)")
def test_unknown_sort_field_returns_400(products_api: ProductsApi) -> None:
    expect(products_api.list(sortBy="no_such_field", limit=1)).status(400)


@pytest.mark.tc("DJ-BUG-007")
@pytest.mark.xfail(
    strict=True,
    reason="BUG: DJ-007 products with the same stock get different availabilityStatus "
    "(stock 7: 'In Stock' for some, 'Low Stock' for others)",
)
def test_same_stock_level_always_has_the_same_availability_status(
    catalogue: list[dict[str, Any]],
) -> None:
    statuses: dict[int, set[str]] = defaultdict(set)
    for p in catalogue:
        statuses[p["stock"]].add(p["availabilityStatus"])
    conflicting = {stock: sorted(s) for stock, s in statuses.items() if len(s) > 1}
    assert conflicting == {}


@pytest.mark.tc("DJ-BUG-008")
@pytest.mark.parametrize("method", ["put", "patch"])
@pytest.mark.xfail(
    strict=True,
    reason="BUG: DJ-008 PUT/PATCH /products/{id} return a partial product: 11 fields "
    "(sku, reviews, meta, dimensions, ...) are missing, but the docs promise the full product",
)
def test_update_returns_the_full_product(products_api: ProductsApi, method: str) -> None:
    call = products_api.replace if method == "put" else products_api.update
    response = call(1, {"title": "Renamed"})

    expect(response).status(200)
    Product.model_validate(response.json())  # fails on every missing required field
