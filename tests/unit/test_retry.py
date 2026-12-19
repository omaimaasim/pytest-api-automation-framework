from datetime import UTC, datetime

import httpx
import pytest

from apiframework.core.retry import RetryPolicy, parse_retry_after


def _resp(status: int, headers: dict[str, str] | None = None) -> httpx.Response:
    return httpx.Response(status, headers=headers or {})


@pytest.mark.parametrize(
    ("value", "expected"),
    [("5", 5.0), (None, None), ("", None), ("soon", None), ("Wed, 21 Oct 2026 07:28:10 GMT", 10.0)],
)
def test_parse_retry_after(value: str | None, expected: float | None) -> None:
    now = datetime(2026, 10, 21, 7, 28, 0, tzinfo=UTC)
    assert parse_retry_after(value, now=now) == expected


def test_past_http_date_means_retry_now() -> None:
    now = datetime(2026, 10, 21, 8, 0, 0, tzinfo=UTC)
    assert parse_retry_after("Wed, 21 Oct 2026 07:28:10 GMT", now=now) == 0.0


def test_transient_errors_are_retried_only_for_idempotent_methods() -> None:
    policy = RetryPolicy(max_retries=2, backoff_s=0.5)
    assert policy.delay_after_response(0, "GET", _resp(503)) == 0.5
    assert policy.delay_after_response(1, "DELETE", _resp(502)) == 1.0
    assert policy.delay_after_response(0, "POST", _resp(503)) is None
    assert policy.delay_after_response(0, "PATCH", _resp(504)) is None
    assert policy.delay_after_response(0, "GET", _resp(500)) is None
    assert policy.delay_after_response(2, "GET", _resp(503)) is None


def test_429_is_retried_for_any_method_and_respects_retry_after_cap() -> None:
    policy = RetryPolicy(max_retries=1, backoff_s=0.5, max_retry_after_s=3)
    assert policy.delay_after_response(0, "POST", _resp(429, {"Retry-After": "2"})) == 2.0
    assert policy.delay_after_response(0, "POST", _resp(429, {"Retry-After": "60"})) == 3.0
    assert policy.delay_after_response(0, "POST", _resp(429)) == 0.5
    assert policy.delay_after_response(1, "POST", _resp(429)) is None


def test_transport_errors_retry_only_idempotent_methods() -> None:
    policy = RetryPolicy(max_retries=1, backoff_s=0.2)
    err = httpx.ConnectError("boom")
    assert policy.delay_after_error(0, "GET", err) == 0.2
    assert policy.delay_after_error(0, "POST", err) is None
    assert policy.delay_after_error(1, "GET", err) is None


def test_non_transient_transport_errors_are_never_retried() -> None:
    policy = RetryPolicy(max_retries=3)
    assert policy.delay_after_error(0, "GET", httpx.LocalProtocolError("bad header")) is None
    assert policy.delay_after_error(0, "GET", httpx.ReadTimeout("slow")) is not None
    assert policy.delay_after_error(0, "GET", httpx.RemoteProtocolError("reset")) is not None
