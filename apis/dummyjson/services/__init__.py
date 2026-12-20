"""Service objects for DummyJSON. Tests call these, never raw URLs."""

from __future__ import annotations

from typing import Any, ClassVar

from apiframework.core.response import ApiResponse
from apiframework.core.service import BaseService
from apis.dummyjson.models import NewProduct


class ProductsApi(BaseService):
    resource: ClassVar[str] = "/products"

    def list(self, **params: Any) -> ApiResponse:
        """``limit``, ``skip``, ``select``, ``sortBy``, ``order``, ``modifiedAfter``..."""
        return self.client.get(self.path(), params=params)

    def get(self, product_id: int | str, **params: Any) -> ApiResponse:
        return self.client.get(self.path(product_id), params=params)

    def search(self, q: str, **params: Any) -> ApiResponse:
        return self.client.get(self.path("search"), params={"q": q, **params})

    def categories(self) -> ApiResponse:
        return self.client.get(self.path("categories"))

    def category_list(self) -> ApiResponse:
        return self.client.get(self.path("category-list"))

    def by_category(self, slug: str, **params: Any) -> ApiResponse:
        return self.client.get(self.path("category", slug), params=params)

    # Writes: DummyJSON simulates them and stores nothing.
    def add(self, product: NewProduct | dict[str, Any]) -> ApiResponse:
        body = product.model_dump(exclude_none=True) if isinstance(product, NewProduct) else product
        return self.client.post(self.path("add"), json=body)

    def replace(self, product_id: int | str, body: dict[str, Any]) -> ApiResponse:
        return self.client.put(self.path(product_id), json=body)

    def update(self, product_id: int | str, body: dict[str, Any]) -> ApiResponse:
        return self.client.patch(self.path(product_id), json=body)

    def delete(self, product_id: int | str) -> ApiResponse:
        return self.client.delete(self.path(product_id))


class ProtectedProductsApi(ProductsApi):
    """The same products endpoints behind ``/auth`` (Bearer token required)."""

    resource: ClassVar[str] = "/auth/products"


class AuthApi(BaseService):
    resource: ClassVar[str] = "/auth"

    def login(
        self, username: str, password: str, expires_in_mins: int | None = None
    ) -> ApiResponse:
        body: dict[str, Any] = {"username": username, "password": password}
        if expires_in_mins is not None:
            body["expiresInMins"] = expires_in_mins
        return self.client.post(self.path("login"), json=body)

    def me(self, token: str) -> ApiResponse:
        return self.client.get(self.path("me"), headers={"Authorization": f"Bearer {token}"})

    def refresh(self, refresh_token: str, expires_in_mins: int | None = None) -> ApiResponse:
        body: dict[str, Any] = {"refreshToken": refresh_token}
        if expires_in_mins is not None:
            body["expiresInMins"] = expires_in_mins
        return self.client.post(self.path("refresh"), json=body)
