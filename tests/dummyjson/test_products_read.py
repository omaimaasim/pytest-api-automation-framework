"""Reading the catalogue: list, single product, pagination, select, sort, search, categories."""

from __future__ import annotations

import re
from typing import Any

import pytest

from apiframework.assertions.expect import expect, soft_assertions
from apis.dummyjson import schema
from apis.dummyjson.models import Product, ProductPage
from apis.dummyjson.services import ProductsApi

pytestmark = pytest.mark.regression

DEFAULT_PAGE_SIZE = 30  # documented default


def natural_key(value: object) -> object:
    """Case-insensitive, number-aware order: "iPhone 6" < "iPhone 12" < "Lamp"."""
    if not isinstance(value, str):
        return value
    return [int(part) if part.isdigit() else part.casefold() for part in re.split(r"(\d+)", value)]


@pytest.mark.smoke
@pytest.mark.contract
@pytest.mark.tc("DJ-PRD-001")
def test_list_returns_the_first_page_of_30_products(
    products_api: ProductsApi, catalogue: list[dict[str, Any]]
) -> None:
    response = products_api.list()

    expect(response).status(200).schema(schema("product_page.json"))
    page = expect(response).model(ProductPage)
    assert (page.skip, page.limit, page.total) == (0, DEFAULT_PAGE_SIZE, len(catalogue))
    assert [p.id for p in page.products] == [p["id"] for p in catalogue[:DEFAULT_PAGE_SIZE]]


@pytest.mark.smoke
@pytest.mark.contract
@pytest.mark.tc("DJ-PRD-002")
def test_get_product_returns_the_same_data_as_the_catalogue(
    products_api: ProductsApi, catalogue: list[dict[str, Any]]
) -> None:
    expected = catalogue[len(catalogue) // 2]

    response = products_api.get(expected["id"])

    expect(response).status(200).schema(schema("product.json"))
    assert expect(response).model(Product).model_dump(exclude_none=True) == expected


@pytest.mark.tc("DJ-PRD-003")
@pytest.mark.parametrize(
    ("limit", "skip"),
    [(10, 0), (10, 10), (1, 0), (5, -1)],  # -1: the last full page
    ids=["first-page", "second-page", "single-item", "near-the-end"],
)
def test_limit_and_skip_return_the_matching_slice(
    products_api: ProductsApi, catalogue: list[dict[str, Any]], limit: int, skip: int
) -> None:
    if skip < 0:
        skip = len(catalogue) - limit

    response = products_api.list(limit=limit, skip=skip, select="title")

    expect(response).status(200)
    body = response.json()
    assert (body["skip"], body["limit"], body["total"]) == (skip, limit, len(catalogue))
    assert [p["id"] for p in body["products"]] == [p["id"] for p in catalogue[skip : skip + limit]]


@pytest.mark.tc("DJ-PRD-004")
def test_limit_zero_returns_every_product(catalogue: list[dict[str, Any]]) -> None:
    ids = [p["id"] for p in catalogue]
    assert len(ids) == len(set(ids)) > DEFAULT_PAGE_SIZE


@pytest.mark.tc("DJ-PRD-005")
def test_skip_past_the_end_returns_an_empty_page(
    products_api: ProductsApi, catalogue: list[dict[str, Any]]
) -> None:
    response = products_api.list(skip=len(catalogue) + 6, select="title")

    expect(response).status(200).json_path("products", equals=[]).json_path(
        "total", equals=len(catalogue)
    )


@pytest.mark.tc("DJ-PRD-006")
def test_select_returns_only_the_id_and_the_chosen_fields(products_api: ProductsApi) -> None:
    response = products_api.list(limit=5, select="title,price")

    expect(response).status(200)
    assert all(set(p) == {"id", "title", "price"} for p in response.json()["products"])


@pytest.mark.tc("DJ-PRD-007")
@pytest.mark.parametrize("order", ["asc", "desc"])
@pytest.mark.parametrize("field", ["price", "rating", "title"])
def test_sort_orders_the_whole_catalogue(
    products_api: ProductsApi, catalogue: list[dict[str, Any]], field: str, order: str
) -> None:
    response = products_api.list(limit=0, select=field, sortBy=field, order=order)

    expect(response).status(200)
    values = [p[field] for p in response.json()["products"]]
    assert len(values) == len(catalogue)
    assert values == sorted(values, key=natural_key, reverse=order == "desc")


@pytest.mark.smoke
@pytest.mark.tc("DJ-PRD-008")
def test_search_finds_products_by_a_word_from_their_title(
    products_api: ProductsApi, catalogue: list[dict[str, Any]]
) -> None:
    target = next(p for p in catalogue if p["title"].startswith("iPhone"))
    term = "iphone"  # lower case: search must be case-insensitive

    response = products_api.search(term, limit=0)

    expect(response).status(200).schema(schema("product_page.json"))
    found = response.json()["products"]
    assert target["id"] in [p["id"] for p in found]
    with soft_assertions() as soft:
        for p in found:
            text = f"{p['title']} {p['description']}".lower()
            soft.check(term in text, f"product {p['id']} does not mention {term!r}")


@pytest.mark.tc("DJ-PRD-009")
def test_search_without_matches_returns_an_empty_page(products_api: ProductsApi) -> None:
    response = products_api.search("zz-no-such-product-zz")

    expect(response).status(200).json_path("products", equals=[]).json_path("total", equals=0)


@pytest.mark.contract
@pytest.mark.tc("DJ-CAT-001")
def test_categories_and_category_list_describe_the_same_categories(
    products_api: ProductsApi, category_slugs: list[str]
) -> None:
    response = products_api.categories()

    expect(response).status(200).schema(schema("categories.json"))
    assert [c["slug"] for c in response.json()] == category_slugs


@pytest.mark.tc("DJ-CAT-002")
def test_category_returns_exactly_the_products_of_that_category(
    products_api: ProductsApi, catalogue: list[dict[str, Any]], category_slugs: list[str]
) -> None:
    slug = category_slugs[0]
    expected = [p["id"] for p in catalogue if p["category"] == slug]

    response = products_api.by_category(slug, limit=0, select="category")

    expect(response).status(200).json_path("total", equals=len(expected))
    products = response.json()["products"]
    assert [p["id"] for p in products] == expected
    assert {p["category"] for p in products} == {slug}


@pytest.mark.tc("DJ-PRD-010")
def test_modified_after_returns_products_updated_at_or_after_that_time(
    products_api: ProductsApi, catalogue: list[dict[str, Any]]
) -> None:
    """The boundary is inclusive (observed; the docs do not define it): a product
    updated exactly at the cutoff is included."""
    stamps = sorted(p["meta"]["updatedAt"] for p in catalogue)
    cutoff = stamps[len(stamps) // 2]
    expected = {p["id"] for p in catalogue if p["meta"]["updatedAt"] >= cutoff}

    response = products_api.list(limit=0, modifiedAfter=cutoff, select="meta")

    expect(response).status(200).json_path("total", equals=len(expected))
    found = response.json()["products"]
    assert {p["id"] for p in found} == expected
    assert all(p["meta"]["updatedAt"] >= cutoff for p in found)
