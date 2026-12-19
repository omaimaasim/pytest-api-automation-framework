"""Pydantic models for the fake API: request builders and strict response contracts."""

from __future__ import annotations

from typing import Literal

from pydantic import BaseModel, ConfigDict, Field


class Contract(BaseModel):
    """Response contract: unknown fields fail the test (catches unplanned data exposure)."""

    model_config = ConfigDict(extra="forbid")


class NewUser(BaseModel):
    name: str
    email: str
    age: int | None = None
    role: Literal["user", "admin"] = "user"


class User(Contract):
    id: int
    name: str
    email: str
    age: int | None
    role: Literal["user", "admin"]
    created_at: str


class UserPage(Contract):
    items: list[User]
    page: int
    size: int
    total: int


class OrderItem(BaseModel):
    sku: str
    quantity: int
    unit_price: str


class Order(Contract):
    id: int
    user_id: int
    items: list[OrderItem]
    currency: Literal["USD", "EUR", "PKR"]
    total: str
    status: Literal["created", "cancelled", "paid"]


class Payment(Contract):
    payment_id: str
    order_id: int
    amount: str
    currency: str
    status: Literal["captured"]


class ErrorDetail(BaseModel):
    code: str
    message: str
    details: list[dict[str, str]] | None = None


class ErrorResponse(Contract):
    error: ErrorDetail


class Token(Contract):
    access_token: str
    token_type: Literal["Bearer"]
    expires_in: int = Field(gt=0)
