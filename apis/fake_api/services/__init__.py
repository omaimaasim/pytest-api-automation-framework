"""Service objects for the fake API. Tests call these, never raw URLs."""

from __future__ import annotations

from typing import Any

from apiframework.core.response import ApiResponse
from apiframework.core.service import BaseService
from apis.fake_api.models import NewUser


class AuthApi(BaseService):
    resource = "/auth"

    def login(self, username: str, password: str) -> ApiResponse:
        return self.client.post(
            self.path("login"), json={"username": username, "password": password}
        )

    def logout(self, token: str) -> ApiResponse:
        return self.client.post(self.path("logout"), headers={"Authorization": f"Bearer {token}"})

    def expired_token(self) -> str:
        """Test hook of the fake API: an already-expired token."""
        token: str = self.client.post("/_test/expired-token").json()["access_token"]
        return token


class UsersApi(BaseService):
    resource = "/users"

    def create(self, user: NewUser | dict[str, Any], **kwargs: Any) -> ApiResponse:
        payload = user.model_dump(exclude_none=True) if isinstance(user, NewUser) else user
        return self.client.post(self.path(), json=payload, **kwargs)

    def get(self, user_id: int | str, **kwargs: Any) -> ApiResponse:
        return self.client.get(self.path(user_id), **kwargs)

    def list(self, **params: Any) -> ApiResponse:
        return self.client.get(self.path(), params=params)

    def replace(self, user_id: int, payload: dict[str, Any]) -> ApiResponse:
        return self.client.put(self.path(user_id), json=payload)

    def update(self, user_id: int, changes: dict[str, Any]) -> ApiResponse:
        return self.client.patch(self.path(user_id), json=changes)

    def delete(self, user_id: int) -> ApiResponse:
        return self.client.delete(self.path(user_id))


class OrdersApi(BaseService):
    resource = "/orders"

    def create(
        self, user_id: int, items: list[dict[str, Any]], currency: str = "USD"
    ) -> ApiResponse:
        return self.client.post(
            self.path(), json={"user_id": user_id, "items": items, "currency": currency}
        )

    def get(self, order_id: int) -> ApiResponse:
        return self.client.get(self.path(order_id))

    def cancel(self, order_id: int) -> ApiResponse:
        return self.client.post(self.path(order_id, "cancel"))

    def pay(
        self,
        order_id: int,
        method: str = "card",
        callback_url: str | None = None,
        idempotency_key: str | None = None,
    ) -> ApiResponse:
        body: dict[str, Any] = {"method": method}
        if callback_url:
            body["callback_url"] = callback_url
        headers = {"Idempotency-Key": idempotency_key} if idempotency_key else None
        return self.client.post(self.path(order_id, "pay"), json=body, headers=headers)


class ReportsApi(BaseService):
    resource = "/reports"

    def start(self, report_type: str = "users_summary") -> ApiResponse:
        return self.client.post(self.path(), json={"type": report_type})

    def status(self, job_id: str) -> ApiResponse:
        return self.client.get(self.path(job_id))


class FilesApi(BaseService):
    resource = "/files"

    def upload(
        self, filename: str, content: bytes, content_type: str = "application/octet-stream"
    ) -> ApiResponse:
        return self.client.post(self.path(), files={"file": (filename, content, content_type)})

    def download(self, file_id: str) -> ApiResponse:
        return self.client.get(self.path(file_id))


class ResilienceApi(BaseService):
    """Endpoints that simulate an unstable environment (transient 503, 429)."""

    def unstable(self, key: str, fail_times: int, **kwargs: Any) -> ApiResponse:
        return self.client.get("/unstable", params={"key": key, "fail_times": fail_times}, **kwargs)

    def rate_limited(self, key: str) -> ApiResponse:
        return self.client.get("/rate-limited", params={"key": key})
