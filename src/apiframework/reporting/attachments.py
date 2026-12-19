"""Attach request/response details to the Allure report (always masked)."""

from __future__ import annotations

import contextlib
import json
from typing import TYPE_CHECKING

import allure

from apiframework.core.masking import mask_headers, mask_text

if TYPE_CHECKING:
    from apiframework.core.response import ApiResponse

_MAX_BODY_CHARS = 20_000


def attach_exchange(response: ApiResponse) -> None:
    """Attach one HTTP exchange: curl (request) + status/headers/body (response)."""
    name = f"{response.request.method} {response.request.url.path} -> {response.status_code}"
    allure.attach(
        response.curl(),
        name=f"{name} | request (curl)",
        attachment_type=allure.attachment_type.TEXT,
    )
    allure.attach(
        _response_text(response),
        name=f"{name} | response ({response.elapsed_ms:.0f} ms)",
        attachment_type=allure.attachment_type.TEXT,
    )


def attach_json(name: str, data: object) -> None:
    allure.attach(
        json.dumps(data, indent=2, ensure_ascii=False, default=str),
        name=name,
        attachment_type=allure.attachment_type.JSON,
    )


def _response_text(response: ApiResponse) -> str:
    headers = "\n".join(f"{k}: {v}" for k, v in mask_headers(dict(response.headers)).items())
    content_type = response.content_type
    if (
        content_type.startswith(("application/json", "text/", "application/xml"))
        or "+json" in content_type
    ):
        body = mask_text(response.text)
        with contextlib.suppress(ValueError):
            body = json.dumps(json.loads(body), indent=2, ensure_ascii=False)
    else:
        body = f"<{len(response.content)} bytes of {content_type or 'unknown type'}>"
    if len(body) > _MAX_BODY_CHARS:
        body = body[:_MAX_BODY_CHARS] + "\n...<truncated>"
    return f"HTTP {response.status_code}\n{headers}\n\n{body}"
