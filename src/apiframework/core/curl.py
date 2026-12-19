"""Render an httpx request as a copy-pasteable curl command (secrets masked)."""

from __future__ import annotations

import shlex

import httpx

from apiframework.core.masking import mask_headers, mask_text, mask_url

_MAX_BODY_CHARS = 5000


def to_curl(request: httpx.Request) -> str:
    parts = ["curl", "-X", request.method, shlex.quote(mask_url(str(request.url)))]
    for name, value in mask_headers(dict(request.headers)).items():
        if name.lower() in {"content-length", "host"}:
            continue
        parts += ["-H", shlex.quote(f"{name}: {value}")]
    body = _body_text(request)
    if body:
        parts += ["--data-raw", shlex.quote(body)]
    return " ".join(parts)


def _body_text(request: httpx.Request) -> str:
    content_type = request.headers.get("content-type", "")
    if content_type.startswith("multipart/"):
        size = request.headers.get("content-length", "?")
        return f"<multipart body, {size} bytes>"
    try:
        raw = request.content
    except httpx.RequestNotRead:
        return "<streamed body>"
    if not raw:
        return ""
    try:
        text = raw.decode("utf-8")
    except UnicodeDecodeError:
        return f"<binary body, {len(raw)} bytes>"
    text = mask_text(text)
    return text if len(text) <= _MAX_BODY_CHARS else text[:_MAX_BODY_CHARS] + "...<truncated>"
