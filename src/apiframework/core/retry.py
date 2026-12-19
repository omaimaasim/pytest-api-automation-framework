"""Retry policy: safe retries only.

* Transient failures (502/503/504, connection errors, timeouts) are retried only
  for idempotent methods, so a retry can never create a duplicate order/payment.
* 429 Too Many Requests is retried for any method (the server did not process it),
  waiting as long as ``Retry-After`` says, capped at ``max_retry_after_s``.
* Backoff is exponential: backoff_s, 2*backoff_s, 4*backoff_s ...
"""

from __future__ import annotations

import email.utils
import time
from collections.abc import Callable
from dataclasses import dataclass, field
from datetime import UTC, datetime

import httpx

IDEMPOTENT_METHODS = frozenset({"GET", "HEAD", "OPTIONS", "PUT", "DELETE"})
TRANSIENT_STATUSES = frozenset({502, 503, 504})
TOO_MANY_REQUESTS = 429
# Network-level failures worth retrying. Errors like LocalProtocolError mean the
# request itself is invalid, so retrying would only hide a test bug.
TRANSIENT_ERRORS: tuple[type[httpx.TransportError], ...] = (
    httpx.TimeoutException,
    httpx.NetworkError,
    httpx.RemoteProtocolError,
)


@dataclass
class RetryPolicy:
    max_retries: int = 2
    backoff_s: float = 0.5
    max_retry_after_s: float = 10.0
    sleep: Callable[[float], None] = field(default=time.sleep, repr=False)

    def delay_after_response(
        self, attempt: int, method: str, response: httpx.Response
    ) -> float | None:
        """Seconds to wait before the next attempt, or ``None`` to stop retrying.
        ``attempt`` is 0 for the first try."""
        if attempt >= self.max_retries:
            return None
        if response.status_code == TOO_MANY_REQUESTS:
            retry_after = parse_retry_after(response.headers.get("retry-after"))
            delay = retry_after if retry_after is not None else self._backoff(attempt)
            return min(delay, self.max_retry_after_s)
        if response.status_code in TRANSIENT_STATUSES and method.upper() in IDEMPOTENT_METHODS:
            return self._backoff(attempt)
        return None

    def delay_after_error(
        self, attempt: int, method: str, error: httpx.TransportError
    ) -> float | None:
        if not isinstance(error, TRANSIENT_ERRORS):
            return None
        if attempt >= self.max_retries or method.upper() not in IDEMPOTENT_METHODS:
            return None
        return self._backoff(attempt)

    def _backoff(self, attempt: int) -> float:
        return float(self.backoff_s * (2**attempt))


def parse_retry_after(value: str | None, now: datetime | None = None) -> float | None:
    """``Retry-After`` is either delta-seconds or an HTTP date."""
    if not value:
        return None
    value = value.strip()
    if value.isdigit():
        return float(value)
    try:
        when = email.utils.parsedate_to_datetime(value)
    except (TypeError, ValueError):
        return None
    if when.tzinfo is None:
        when = when.replace(tzinfo=UTC)
    current = now or datetime.now(UTC)
    return max(0.0, (when - current).total_seconds())


NO_RETRY = RetryPolicy(max_retries=0)
