"""ApiResponse: a thin, report-friendly wrapper around ``httpx.Response``."""

from __future__ import annotations

import json
from dataclasses import dataclass, field
from typing import Any

import httpx

from apiframework.core.curl import to_curl
from apiframework.serializers.codecs import decode


@dataclass(frozen=True)
class ApiResponse:
    raw: httpx.Response
    elapsed_ms: float
    attempts: int = 1
    service: str = ""
    _cache: dict[str, Any] = field(default_factory=dict, repr=False, compare=False)

    @property
    def status_code(self) -> int:
        return self.raw.status_code

    @property
    def headers(self) -> httpx.Headers:
        return self.raw.headers

    @property
    def text(self) -> str:
        return self.raw.text

    @property
    def content(self) -> bytes:
        return self.raw.content

    @property
    def request(self) -> httpx.Request:
        return self.raw.request

    @property
    def content_type(self) -> str:
        return str(self.raw.headers.get("content-type", ""))

    def json(self) -> Any:
        """Parsed JSON body. Raises an AssertionError with the body preview if it is not JSON,
        so the report shows *what* came back instead of a bare decode error."""
        if "json" not in self._cache:
            try:
                self._cache["json"] = self.raw.json()
            except (json.JSONDecodeError, UnicodeDecodeError) as exc:
                preview = self.text[:500]
                raise AssertionError(
                    f"Expected a JSON body from {self.request.method} {self.request.url} "
                    f"(status {self.status_code}) but got: {preview!r}"
                ) from exc
        return self._cache["json"]

    @property
    def body(self) -> Any:
        """Body decoded by content type (JSON, XML, text), or raw bytes."""
        if "body" not in self._cache:
            self._cache["body"] = decode(self.content, self.content_type)
        return self._cache["body"]

    def curl(self) -> str:
        return to_curl(self.request)

    def __str__(self) -> str:
        return (
            f"{self.request.method} {self.request.url} -> {self.status_code} "
            f"in {self.elapsed_ms:.0f} ms (attempts: {self.attempts})"
        )
