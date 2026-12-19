"""Helpers for framework unit tests. No network: every HTTP call goes to an
in-memory httpx.MockTransport."""

from __future__ import annotations

from collections.abc import Callable
from typing import Any

import httpx
import pytest

from apiframework.config.settings import AuthConfig, ServiceConfig
from apiframework.core.client import HttpClient
from apiframework.core.response import ApiResponse
from apiframework.core.retry import RetryPolicy

BASE_URL = "https://api.example.test"


def pytest_collection_modifyitems(items: list[pytest.Item]) -> None:
    for item in items:
        if "tests/unit/" in item.nodeid:
            item.add_marker(pytest.mark.unit)


def make_config(**overrides: Any) -> ServiceConfig:
    values: dict[str, Any] = {"name": "svc", "base_url": BASE_URL, "timeout_s": 5}
    values.update(overrides)
    return ServiceConfig(**values)


class Recorder:
    """MockTransport handler that records requests and replays queued responses."""

    def __init__(
        self, *responses: httpx.Response | Exception | Callable[[httpx.Request], httpx.Response]
    ) -> None:
        self.requests: list[httpx.Request] = []
        self._responses = list(responses)

    def __call__(self, request: httpx.Request) -> httpx.Response:
        request.read()
        self.requests.append(request)
        item = self._responses.pop(0) if len(self._responses) > 1 else self._responses[0]
        if isinstance(item, Exception):
            raise item
        if callable(item) and not isinstance(item, httpx.Response):
            return item(request)
        return item


@pytest.fixture
def sleeps() -> list[float]:
    return []


@pytest.fixture
def make_client(sleeps: list[float]) -> Callable[..., HttpClient]:
    def _make(
        handler: Callable[[httpx.Request], httpx.Response],
        auth: httpx.Auth | None = None,
        max_retries: int = 2,
        **config: Any,
    ) -> HttpClient:
        policy = RetryPolicy(
            max_retries=max_retries, backoff_s=0.1, max_retry_after_s=5, sleep=sleeps.append
        )
        return HttpClient(
            make_config(**config),
            auth=auth,
            retry=policy,
            transport=httpx.MockTransport(handler),
            attach_to_report=False,
        )

    return _make


def api_response(
    status: int = 200,
    *,
    json: Any = None,
    text: str | None = None,
    headers: dict[str, str] | None = None,
    elapsed_ms: float = 10.0,
    method: str = "GET",
    url: str = f"{BASE_URL}/thing",
) -> ApiResponse:
    kwargs: dict[str, Any] = {"headers": headers or {}, "request": httpx.Request(method, url)}
    if json is not None:
        kwargs["json"] = json
    elif text is not None:
        kwargs["text"] = text
    return ApiResponse(httpx.Response(status, **kwargs), elapsed_ms)


__all__ = ["BASE_URL", "AuthConfig", "Recorder", "api_response", "make_config"]
