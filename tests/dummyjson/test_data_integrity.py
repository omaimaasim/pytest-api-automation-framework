"""Catalogue data integrity and business rules, checked over every product.

DummyJSON documents no business rules: the rules here are agreed assumptions
(docs/ONBOARDING_DUMMYJSON_PRODUCTS.md, decision 4). They reuse the catalogue
fetched once per worker, so they cost no extra requests.
"""

from __future__ import annotations

import re
from collections import Counter
from typing import Any

import pytest

from apiframework.assertions.expect import soft_assertions
from apis.dummyjson.models import Product
from apis.dummyjson.services import ProductsApi

pytestmark = pytest.mark.regression

EMAIL = re.compile(r"^[^@\s]+@[^@\s]+\.[^@\s]+$")


@pytest.mark.contract
@pytest.mark.tc("DJ-INT-001")
def test_every_product_matches_the_product_contract(catalogue: list[dict[str, Any]]) -> None:
    with soft_assertions() as soft:
        for raw in catalogue:
            try:
                Product.model_validate(raw)
            except ValueError as exc:
                soft.failures.append(f"product {raw.get('id')}: {exc}")


@pytest.mark.tc("DJ-INT-002")
def test_ids_are_unique_and_skus_are_unique(catalogue: list[dict[str, Any]]) -> None:
    ids = [p["id"] for p in catalogue]
    skus = Counter(p["sku"] for p in catalogue)
    assert len(ids) == len(set(ids))
    assert [s for s, n in skus.items() if n > 1] == []


@pytest.mark.tc("DJ-INT-003")
def test_every_product_category_is_a_known_category(
    catalogue: list[dict[str, Any]], category_slugs: list[str]
) -> None:
    unknown = {p["id"]: p["category"] for p in catalogue if p["category"] not in category_slugs}
    assert unknown == {}


@pytest.mark.tc("DJ-INT-004")
def test_every_category_has_products(
    catalogue: list[dict[str, Any]], category_slugs: list[str]
) -> None:
    counts = Counter(p["category"] for p in catalogue)
    assert [slug for slug in category_slugs if counts[slug] == 0] == []
    assert sum(counts.values()) == len(catalogue)


@pytest.mark.tc("DJ-BR-001")
def test_prices_discounts_ratings_and_quantities_are_in_range(
    catalogue: list[dict[str, Any]],
) -> None:
    """Assumed rules: price > 0, discount 0-100 %, rating 0-5, stock >= 0,
    minimum order quantity >= 1, weight and dimensions > 0."""
    with soft_assertions() as soft:
        for p in catalogue:
            pid = p["id"]
            checks = {
                "price > 0": p["price"] > 0,
                "0 <= discountPercentage <= 100": 0 <= p["discountPercentage"] <= 100,
                "0 <= rating <= 5": 0 <= p["rating"] <= 5,
                "stock >= 0": p["stock"] >= 0,
                "minimumOrderQuantity >= 1": p["minimumOrderQuantity"] >= 1,
                "weight > 0": p["weight"] > 0,
                "dimensions > 0": all(v > 0 for v in p["dimensions"].values()),
            }
            soft.failures.extend(f"product {pid}: {rule}" for rule, ok in checks.items() if not ok)


@pytest.mark.tc("DJ-BR-002")
def test_out_of_stock_means_zero_stock(catalogue: list[dict[str, Any]]) -> None:
    wrong = [
        p["id"]
        for p in catalogue
        if (p["stock"] == 0) != (p["availabilityStatus"] == "Out of Stock")
    ]
    assert wrong == []


@pytest.mark.tc("DJ-BR-003")
def test_reviews_have_ratings_from_1_to_5_and_valid_emails(
    catalogue: list[dict[str, Any]],
) -> None:
    with soft_assertions() as soft:
        for p in catalogue:
            for i, r in enumerate(p["reviews"]):
                if not 1 <= r["rating"] <= 5:
                    soft.failures.append(f"product {p['id']} review {i}: rating {r['rating']}")
                if not EMAIL.match(r["reviewerEmail"]):
                    soft.failures.append(
                        f"product {p['id']} review {i}: email {r['reviewerEmail']}"
                    )


@pytest.mark.tc("DJ-BR-004")
def test_created_at_is_not_after_updated_at(catalogue: list[dict[str, Any]]) -> None:
    wrong = [p["id"] for p in catalogue if p["meta"]["createdAt"] > p["meta"]["updatedAt"]]
    assert wrong == []


@pytest.mark.security
@pytest.mark.tc("DJ-SEC-001")
def test_all_media_links_use_https(catalogue: list[dict[str, Any]]) -> None:
    insecure = [
        (p["id"], url)
        for p in catalogue
        for url in [p["thumbnail"], p["meta"]["qrCode"], *p["images"]]
        if not url.startswith("https://")
    ]
    assert insecure == []


@pytest.mark.tc("DJ-INT-005")
def test_list_total_matches_the_sum_over_categories(
    products_api: ProductsApi, catalogue: list[dict[str, Any]], category_slugs: list[str]
) -> None:
    """Cross-endpoint consistency: three category endpoints agree with the catalogue."""
    for slug in category_slugs[:3]:
        response = products_api.by_category(slug, limit=1, select="id")
        assert response.status_code == 200, response
        assert response.json()["total"] == sum(p["category"] == slug for p in catalogue), slug
