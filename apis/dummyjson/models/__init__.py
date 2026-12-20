"""Pydantic contracts for DummyJSON responses and builders for request bodies.

Contracts forbid unknown fields, so a new or renamed field fails a test instead
of passing silently.
"""

from __future__ import annotations

from typing import Literal

from pydantic import BaseModel, ConfigDict, Field


class Contract(BaseModel):
    model_config = ConfigDict(extra="forbid")


class Dimensions(Contract):
    width: float
    height: float
    depth: float


class Review(Contract):
    rating: int
    comment: str
    date: str
    reviewerName: str  # noqa: N815 - API field name
    reviewerEmail: str  # noqa: N815


class Meta(Contract):
    createdAt: str  # noqa: N815
    updatedAt: str  # noqa: N815
    barcode: str
    qrCode: str  # noqa: N815


AvailabilityStatus = Literal["In Stock", "Low Stock", "Out of Stock"]


class Product(Contract):
    id: int
    title: str
    description: str
    category: str
    price: float
    discountPercentage: float  # noqa: N815
    rating: float
    stock: int
    tags: list[str]
    brand: str | None = None  # absent for about half the catalogue (e.g. groceries)
    sku: str
    weight: float
    dimensions: Dimensions
    warrantyInformation: str  # noqa: N815
    shippingInformation: str  # noqa: N815
    availabilityStatus: AvailabilityStatus  # noqa: N815
    reviews: list[Review]
    returnPolicy: str  # noqa: N815
    minimumOrderQuantity: int  # noqa: N815
    meta: Meta
    images: list[str]
    thumbnail: str


class ProductPage(Contract):
    products: list[Product]
    total: int
    skip: int
    limit: int


class Category(Contract):
    slug: str
    name: str
    url: str


class LoginResponse(Contract):
    id: int
    username: str
    email: str
    firstName: str  # noqa: N815
    lastName: str  # noqa: N815
    gender: str
    image: str
    accessToken: str  # noqa: N815
    refreshToken: str  # noqa: N815


class NewProduct(BaseModel):
    """Body for POST /products/add (the server simulates the write)."""

    title: str
    description: str | None = None
    category: str | None = None
    price: float | None = Field(default=None)
    stock: int | None = None
    brand: str | None = None
