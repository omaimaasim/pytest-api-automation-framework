"""Unstable environments (transient 503, 429) and baseline API security checks."""

from __future__ import annotations

import pytest

from apiframework.assertions.expect import expect
from apiframework.core.client import CORRELATION_HEADER

pytestmark = pytest.mark.regression

INJECTION_STRINGS = [
    "' OR '1'='1",
    "Robert'); DROP TABLE users;--",
    "<script>alert(1)</script>",
    "{{7*7}}",
    "../../etc/passwd",
    "${jndi:ldap://x.test/a}",
]


@pytest.mark.tc("RES-001")
def test_transient_503_on_get_is_retried_until_success(resilience_api, data) -> None:
    response = resilience_api.unstable(data.unique("u"), fail_times=2)

    expect(response).status(200)
    assert response.attempts == 3


@pytest.mark.tc("RES-002")
def test_retries_are_bounded_and_the_last_failure_is_reported(resilience_api, data) -> None:
    response = resilience_api.unstable(data.unique("u"), fail_times=5)

    expect(response).status(503)
    assert response.attempts == 3  # 1 try + max_retries (2) from config


@pytest.mark.tc("RES-003")
def test_429_is_retried_after_the_retry_after_delay(resilience_api, data) -> None:
    response = resilience_api.rate_limited(data.unique("r"))

    expect(response).status(200)
    assert response.attempts == 2


@pytest.mark.security
@pytest.mark.tc("SEC-001")
def test_security_headers_are_present_on_success_and_error_responses(
    users_api, anon_users_api
) -> None:
    for response in (users_api.list(), anon_users_api.list(), users_api.get(999_999)):
        (
            expect(response)
            .header("X-Content-Type-Options", equals="nosniff")
            .header("X-Frame-Options", equals="DENY")
            .header("Cache-Control", contains="no-store")
            .no_header("Server-Timing")
        )


@pytest.mark.security
@pytest.mark.tc("SEC-002")
@pytest.mark.parametrize("payload", INJECTION_STRINGS)
def test_injection_strings_are_stored_as_plain_data(users_api, create_user, payload) -> None:
    name = f"N {payload}"[:50]

    user = create_user(name=name)

    expect(users_api.get(user.id)).status(200).json_path("name", equals=name)
    expect(users_api.list(search=payload[:50])).status(200)


@pytest.mark.security
@pytest.mark.tc("SEC-003")
def test_error_responses_do_not_leak_internals(users_api) -> None:
    responses = [
        users_api.client.post("/users", content=b"{", headers={"Content-Type": "application/json"}),
        users_api.get("not-a-number"),
        users_api.get(999_999),
    ]
    for response in responses:
        expect(response).schema("error.json").body_not_contains(
            "traceback", 'File "', "sqlalchemy", "Exception"
        )


@pytest.mark.security
@pytest.mark.tc("SEC-004")
def test_responses_do_not_expose_internal_fields(users_api, create_user) -> None:
    user = create_user()
    # The response contract forbids unknown fields; 'owner' is internal to the service.
    expect(users_api.get(user.id)).json_path("owner", exists=False).json_path(
        "password", exists=False
    )


@pytest.mark.tc("SEC-005")
def test_correlation_id_is_echoed_for_tracing(users_api) -> None:
    response = users_api.list()

    assert response.headers[CORRELATION_HEADER] == response.request.headers[CORRELATION_HEADER]
