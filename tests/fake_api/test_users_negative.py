"""Users: invalid input, error paths and boundary values (data-driven)."""

from __future__ import annotations

from pathlib import Path

import pytest

from apiframework.assertions.expect import expect
from apiframework.data.factory import load_data

pytestmark = [pytest.mark.regression, pytest.mark.negative]

INVALID_USERS = load_data(Path(__file__).parent / "data" / "invalid_users.yaml")


@pytest.mark.tc("USR-N01")
@pytest.mark.parametrize("case", INVALID_USERS, ids=[c["id"] for c in INVALID_USERS])
def test_invalid_user_payload_is_rejected_with_422_pointing_at_the_field(
    users_api, case, data
) -> None:
    payload = dict(case["payload"])
    if payload.get("email") == "ok@example.test":
        payload["email"] = (
            data.unique_email()
        )  # keep the email valid and unique; only one field is wrong

    response = users_api.create(payload)

    expect(response).status(422).schema("error.json").json_path(
        "error.code", equals="validation_error"
    )
    fields = [d["field"] for d in response.json()["error"]["details"]]
    assert case["field"] in fields, f"expected an error on '{case['field']}', got {fields}"


@pytest.mark.tc("USR-N02")
@pytest.mark.parametrize(("name_length", "age"), [(2, 18), (50, 120)], ids=["minimums", "maximums"])
def test_boundary_values_that_are_valid_are_accepted(
    users_api, new_user, cleanup, name_length, age
) -> None:
    response = users_api.create(new_user(name="N" * name_length, age=age))

    expect(response).status(201)
    cleanup.add("boundary user", lambda: users_api.delete(response.json()["id"]))


@pytest.mark.tc("USR-N03")
def test_duplicate_email_returns_409(users_api, create_user, new_user) -> None:
    existing = create_user()

    response = users_api.create(new_user(email=existing.email.upper()))

    expect(response).status(409).schema("error.json").json_path(
        "error.code", equals="duplicate_email"
    )


@pytest.mark.tc("USR-N04")
def test_malformed_json_returns_400(users_api) -> None:
    response = users_api.client.post(
        "/users", content=b'{"name": "x",', headers={"Content-Type": "application/json"}
    )

    expect(response).status(400).schema("error.json").json_path(
        "error.code", equals="malformed_json"
    )


@pytest.mark.tc("USR-N05")
@pytest.mark.parametrize(
    "content_type", ["text/plain", "application/xml", "application/x-www-form-urlencoded"]
)
def test_non_json_content_type_returns_415(users_api, content_type) -> None:
    response = users_api.client.post(
        "/users", content=b"name=x", headers={"Content-Type": content_type}
    )

    expect(response).status(415).schema("error.json")


@pytest.mark.tc("USR-N06")
@pytest.mark.parametrize("method", ["PUT", "PATCH", "DELETE"])
def test_unsupported_method_on_collection_returns_405(users_api, method) -> None:
    expect(users_api.client.request(method, "/users", json={})).status(405).schema("error.json")


@pytest.mark.tc("USR-N07")
@pytest.mark.parametrize(("user_id", "status"), [(999_999_999, 404), ("abc", 422), (-1, 404)])
def test_unknown_or_invalid_user_id(users_api, user_id, status) -> None:
    expect(users_api.get(user_id)).status(status).schema("error.json")


@pytest.mark.tc("USR-N08")
@pytest.mark.parametrize("params", [{"size": 0}, {"size": 101}, {"page": 0}, {"role": "root"}])
def test_invalid_pagination_and_filters_return_422(users_api, params) -> None:
    expect(users_api.list(**params)).status(422).schema("error.json")


@pytest.mark.tc("USR-N09")
def test_patch_to_an_email_that_belongs_to_someone_else_returns_409(users_api, create_user) -> None:
    first, second = create_user(), create_user()

    expect(users_api.update(second.id, {"email": first.email})).status(409)
