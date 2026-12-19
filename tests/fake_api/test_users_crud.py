"""Users: positive CRUD and HTTP semantics (single-API tests)."""

from __future__ import annotations

import pytest

from apiframework.assertions.expect import expect
from apiframework.data.cleanup import CleanupRegistry
from apis.fake_api.models import User, UserPage

pytestmark = pytest.mark.regression


@pytest.mark.smoke
@pytest.mark.tc("USR-001")
def test_create_user_returns_201_with_location_and_persists(
    users_api, new_user, cleanup: CleanupRegistry
) -> None:
    payload = new_user(age=30)

    response = users_api.create(payload)

    expect(response).status(201).schema("user.json").header(
        "Content-Type", contains="application/json"
    )
    user = expect(response).model(User)
    cleanup.add(f"user {user.id}", lambda: users_api.delete(user.id))
    expect(response).header("Location", equals=f"/users/{user.id}")
    assert (user.name, user.email, user.age, user.role) == (payload.name, payload.email, 30, "user")
    # Read it back: the data is really stored, not just echoed.
    expect(users_api.get(user.id)).status(200).json_path("email", equals=payload.email)


@pytest.mark.smoke
@pytest.mark.tc("USR-002")
def test_get_user_returns_the_same_representation(users_api, create_user) -> None:
    user = create_user()

    fetched = expect(users_api.get(user.id)).status(200).model(User)

    assert fetched == user


@pytest.mark.tc("USR-003")
def test_email_is_normalised_to_lowercase(users_api, create_user, data) -> None:
    mixed = f"{data.unique('Case')}@Example.TEST"

    user = create_user(email=mixed)

    assert user.email == mixed.lower()


@pytest.mark.tc("USR-004")
def test_put_replaces_the_whole_resource(users_api, create_user, data) -> None:
    user = create_user(age=40)
    replacement = {"name": "Replaced Name", "email": data.unique_email()}

    response = users_api.replace(user.id, replacement)

    # age was omitted, so a full replace resets it
    expect(response).status(200).json_path("name", equals="Replaced Name").json_path(
        "age", equals=None
    )


@pytest.mark.tc("USR-005")
def test_patch_changes_only_the_given_fields(users_api, create_user) -> None:
    user = create_user(age=40)

    response = users_api.update(user.id, {"age": 41})

    updated = expect(response).status(200).model(User)
    assert updated.age == 41
    assert (updated.name, updated.email) == (user.name, user.email)


@pytest.mark.smoke
@pytest.mark.tc("USR-006")
def test_delete_removes_the_user_and_is_idempotent_in_effect(users_api, create_user) -> None:
    user = create_user()

    expect(users_api.delete(user.id)).status(204)

    expect(users_api.get(user.id)).status(404).schema("error.json")
    expect(users_api.delete(user.id)).status(
        404
    )  # second delete: same end state, nothing to delete


@pytest.mark.tc("USR-007")
def test_list_is_paginated_and_counts_all_visible_users(users_api, create_user) -> None:
    created = [create_user() for _ in range(3)]

    first = (
        expect(users_api.list(page=1, size=2)).status(200).schema("user_page.json").model(UserPage)
    )
    total_pages = -(-first.total // 2)
    last = expect(users_api.list(page=total_pages, size=2)).status(200).model(UserPage)

    assert first.total >= 3
    assert len(first.items) == 2
    assert 1 <= len(last.items) <= 2
    assert (
        expect(users_api.list(page=total_pages + 1, size=2)).status(200).model(UserPage).items == []
    )
    ids = {u.id for u in created}
    assert ids <= {
        u["id"]
        for p in range(1, total_pages + 1)
        for u in users_api.list(page=p, size=2).json()["items"]
    }


@pytest.mark.tc("USR-008")
def test_list_supports_search_filter(users_api, create_user, data) -> None:
    marker = data.unique("Searchable").replace("_", "")
    match = create_user(name=f"Zed {marker}"[:50])
    create_user()

    page = expect(users_api.list(search=marker)).status(200).model(UserPage)

    assert [u.id for u in page.items] == [match.id]
