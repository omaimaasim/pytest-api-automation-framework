"""Error handling and the simulated writes (add / update / delete).

DummyJSON does not store writes: each write must return the right shape, and the
catalogue must be unchanged afterwards.
"""

from __future__ import annotations

from datetime import datetime
from typing import Any

import pytest

from apiframework.assertions.expect import expect
from apiframework.data.factory import DataContext
from apis.dummyjson import schema
from apis.dummyjson.models import NewProduct, Product
from apis.dummyjson.services import ProductsApi

pytestmark = pytest.mark.regression


# ------------------------------------------------------------------ errors
@pytest.mark.negative
@pytest.mark.tc("DJ-PRD-N01")
@pytest.mark.parametrize("product_id", ["0", "-1", "999999", "abc"])
def test_unknown_product_id_returns_404_naming_the_id(
    products_api: ProductsApi, product_id: str
) -> None:
    response = products_api.get(product_id)

    expect(response).status(404).schema(schema("error.json")).json_path(
        "message", equals=f"Product with id '{product_id}' not found"
    )


@pytest.mark.negative
@pytest.mark.tc("DJ-PRD-N02")
@pytest.mark.parametrize("limit", ["-1", "abc", "-0.5"])
def test_invalid_limit_returns_400(products_api: ProductsApi, limit: str) -> None:
    response = products_api.list(limit=limit)

    expect(response).status(400).schema(schema("error.json")).json_path(
        "message", matches=lambda m: m.startswith("Invalid 'limit'")
    )


@pytest.mark.negative
@pytest.mark.tc("DJ-PRD-N03")
@pytest.mark.parametrize("order", ["sideways", "ASCENDING", "up"])
def test_invalid_sort_order_returns_400(products_api: ProductsApi, order: str) -> None:
    response = products_api.list(sortBy="price", order=order, limit=1)

    expect(response).status(400).json_path(
        "message", matches=lambda m: m.startswith("Invalid 'order'")
    )


@pytest.mark.negative
@pytest.mark.tc("DJ-PRD-N04")
def test_malformed_json_body_returns_400(products_api: ProductsApi) -> None:
    response = products_api.client.post(
        "/products/add", content=b"{not json", headers={"Content-Type": "application/json"}
    )

    expect(response).status(400).schema(schema("error.json"))


@pytest.mark.negative
@pytest.mark.tc("DJ-PRD-N05")
@pytest.mark.parametrize("method", ["put", "patch", "delete"])
def test_writes_to_an_unknown_product_return_404(products_api: ProductsApi, method: str) -> None:
    call = {
        "put": lambda: products_api.replace(999999, {"title": "x"}),
        "patch": lambda: products_api.update(999999, {"title": "x"}),
        "delete": lambda: products_api.delete(999999),
    }[method]

    expect(call()).status(404).json_path("message", equals="Product with id '999999' not found")


# ------------------------------------------------------------------ simulated writes
@pytest.mark.smoke
@pytest.mark.tc("DJ-PRD-W01")
def test_add_returns_201_with_the_new_id_and_the_sent_fields(
    products_api: ProductsApi, catalogue: list[dict[str, Any]], data: DataContext
) -> None:
    new = NewProduct(
        title=data.unique("Pencil"),
        description=data.faker.sentence(),
        category="beauty",
        price=12.5,
        stock=10,
    )

    response = products_api.add(new)

    expect(response).status(201).json_path("id", equals=len(catalogue) + 1)
    assert response.json() == {"id": len(catalogue) + 1, **new.model_dump(exclude_none=True)}


@pytest.mark.tc("DJ-PRD-W02")
@pytest.mark.parametrize("method", ["put", "patch"])
def test_update_returns_the_new_value_and_keeps_the_other_returned_fields(
    products_api: ProductsApi, catalogue: list[dict[str, Any]], method: str, data: DataContext
) -> None:
    """The update response is partial (see DJ-BUG-008); the fields it does return,
    except the changed one, must keep their stored values."""
    original = catalogue[0]
    new_title = data.unique("Renamed")
    call = products_api.replace if method == "put" else products_api.update

    response = call(original["id"], {"title": new_title})

    expect(response).status(200).json_path("id", equals=original["id"])
    updated = response.json()
    assert updated["title"] == new_title
    changed = {k for k, v in updated.items() if k != "title" and original.get(k) != v}
    assert changed == set()


@pytest.mark.tc("DJ-PRD-W03")
def test_delete_returns_the_product_marked_as_deleted(
    products_api: ProductsApi, catalogue: list[dict[str, Any]]
) -> None:
    original = catalogue[1]

    response = products_api.delete(original["id"])

    expect(response).status(200).json_path("isDeleted", equals=True)
    body = response.json()
    deleted_on = body.pop("deletedOn")
    assert datetime.fromisoformat(deleted_on.replace("Z", "+00:00"))
    body.pop("isDeleted")
    assert Product.model_validate(body).id == original["id"]


@pytest.mark.workflow
@pytest.mark.tc("DJ-PRD-W04")
def test_simulated_writes_leave_the_catalogue_unchanged(
    products_api: ProductsApi, catalogue: list[dict[str, Any]]
) -> None:
    target = catalogue[2]
    products_api.update(target["id"], {"title": "changed"})
    products_api.delete(target["id"])
    products_api.add({"title": "new"})

    expect(products_api.get(target["id"])).status(200).json_path("title", equals=target["title"])
    expect(products_api.list(limit=1, select="id")).json_path("total", equals=len(catalogue))
