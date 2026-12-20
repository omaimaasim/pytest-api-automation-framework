"""Masking of secrets and PII before anything is logged or attached to a report."""

from __future__ import annotations

import json
import re
from collections.abc import Mapping
from typing import Any
from urllib.parse import parse_qsl, urlencode, urlsplit, urlunsplit

MASK = "***MASKED***"

SENSITIVE_KEYS: frozenset[str] = frozenset(
    {
        "authorization",
        "proxy-authorization",
        "cookie",
        "set-cookie",
        "x-api-key",
        "api_key",
        "apikey",
        "api-key",
        "password",
        "passwd",
        "secret",
        "client_secret",
        "token",
        "access_token",
        "refresh_token",
        "id_token",
        "x-csrf-token",
        "x-signature",
        "otp",
        "pin",
        "cvv",
        "card_number",
        "ssn",
    }
)

# Any key ending in one of these is sensitive, whatever the naming style:
# accessToken, refresh-token, X_Auth_Token, newPassword, clientSecret, ...
SENSITIVE_SUFFIXES: tuple[str, ...] = (
    "token",
    "password",
    "passwd",
    "secret",
    "apikey",
    "signature",
)

_JWT_PATTERN = re.compile(r"\beyJ[A-Za-z0-9_-]{5,}\.[A-Za-z0-9_-]{5,}\.[A-Za-z0-9_-]+")

_KV_PATTERN = re.compile(
    r"(?P<key>[A-Za-z0-9_-]*(?:"
    + "|".join(re.escape(k) for k in sorted(SENSITIVE_KEYS | set(SENSITIVE_SUFFIXES)))
    + r"))"
    r"(?P<sep>\"?\s*[:=]\s*\"?)(?P<value>[^\"&,\s}]+)",
    re.IGNORECASE,
)


def _normalise(key: str) -> str:
    return key.lower().replace("-", "").replace("_", "")


_NORMALISED_KEYS = frozenset(_normalise(k) for k in SENSITIVE_KEYS)


def is_sensitive(key: str) -> bool:
    """True for known secret names in any style (``refresh_token``, ``refreshToken``,
    ``Refresh-Token``) and for any key ending in a secret word (``newPassword``)."""
    norm = _normalise(key)
    return norm in _NORMALISED_KEYS or norm.endswith(SENSITIVE_SUFFIXES)


def mask_headers(headers: Mapping[str, str]) -> dict[str, str]:
    return {k: (MASK if is_sensitive(k) else v) for k, v in headers.items()}


def mask_data(data: Any) -> Any:
    """Recursively mask sensitive keys in dicts/lists (JSON-like data)."""
    if isinstance(data, Mapping):
        return {
            k: (MASK if isinstance(k, str) and is_sensitive(k) else mask_data(v))
            for k, v in data.items()
        }
    if isinstance(data, list):
        return [mask_data(item) for item in data]
    if isinstance(data, str):
        return _JWT_PATTERN.sub(MASK, data)
    return data


def mask_text(text: str) -> str:
    """Mask secrets inside a text body: JSON is masked structurally,
    anything else (form data, logs) by key=value / "key": "value" patterns."""
    try:
        parsed = json.loads(text)
    except (ValueError, TypeError):
        masked = _KV_PATTERN.sub(lambda m: f"{m['key']}{m['sep']}{MASK}", text)
        return _JWT_PATTERN.sub(MASK, masked)
    return json.dumps(mask_data(parsed), ensure_ascii=False)


def mask_url(url: str) -> str:
    parts = urlsplit(url)
    if not parts.query:
        return url
    query = [(k, MASK if is_sensitive(k) else v) for k, v in parse_qsl(parts.query, True)]
    return urlunsplit(parts._replace(query=urlencode(query, safe="*")))
