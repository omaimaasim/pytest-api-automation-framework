"""Authentication and authorization: 401 vs 403, token lifecycle, API keys,
object-level authorization (IDOR/BOLA) and privilege escalation."""

from __future__ import annotations

import os

import pytest

from apiframework.assertions.expect import expect
from apis.fake_api.models import Token

pytestmark = [pytest.mark.regression, pytest.mark.auth]


@pytest.mark.smoke
@pytest.mark.tc("AUTH-001")
def test_login_with_valid_credentials_returns_a_bearer_token(auth_api) -> None:
    response = auth_api.login(
        os.environ.get("FAKE_API_USER", "alice"),
        os.environ.get("FAKE_API_USER_PASSWORD", "alice-pass"),
    )

    token = expect(response).status(200).model(Token)
    assert token.token_type == "Bearer"
    assert len(token.access_token) >= 20


@pytest.mark.tc("AUTH-002")
@pytest.mark.parametrize(
    ("username", "password"),
    [("alice", "wrong-password"), ("nobody", "alice-pass"), ("ALICE", "alice-pass")],
    ids=["wrong-password", "unknown-user", "username-is-case-sensitive"],
)
def test_login_with_bad_credentials_returns_401_without_saying_which_part_was_wrong(
    auth_api, username, password
) -> None:
    response = auth_api.login(username, password)

    expect(response).status(401).schema("error.json").json_path(
        "error.message", equals="Username or password is incorrect"
    )


@pytest.mark.smoke
@pytest.mark.tc("AUTH-003")
def test_request_without_token_returns_401_with_challenge(anon_users_api) -> None:
    expect(anon_users_api.list()).status(401).header("WWW-Authenticate", equals="Bearer").json_path(
        "error.code", equals="unauthenticated"
    )


@pytest.mark.tc("AUTH-004")
@pytest.mark.parametrize(
    "header",
    ["Bearer not-a-real-token", "Basic YWxpY2U6YWxpY2UtcGFzcw==", "Bearer", "bearer valid-looking"],
)
def test_invalid_credentials_in_header_return_401(anon_users_api, header) -> None:
    expect(anon_users_api.client.get("/users", headers={"Authorization": header})).status(401)


@pytest.mark.tc("AUTH-005")
def test_expired_token_returns_401_token_expired(auth_api, anon_users_api) -> None:
    token = auth_api.expired_token()

    response = anon_users_api.client.get("/users", headers={"Authorization": f"Bearer {token}"})

    expect(response).status(401).json_path("error.code", equals="token_expired")


@pytest.mark.tc("AUTH-006")
def test_token_cannot_be_used_after_logout(auth_api, anon_users_api) -> None:
    token = auth_api.login("bob", "bob-pass").json()["access_token"]
    headers = {"Authorization": f"Bearer {token}"}
    expect(anon_users_api.client.get("/users", headers=headers)).status(200)

    expect(auth_api.logout(token)).status(204)

    expect(anon_users_api.client.get("/users", headers=headers)).status(401)


@pytest.mark.tc("AUTH-007")
def test_api_key_client_can_read_but_not_write(key_users_api, new_user) -> None:
    expect(key_users_api.list()).status(200)

    expect(key_users_api.create(new_user())).status(403).json_path("error.code", equals="forbidden")


@pytest.mark.tc("AUTH-008")
def test_invalid_api_key_returns_401(anon_users_api) -> None:
    expect(anon_users_api.client.get("/users", headers={"X-API-Key": "guessed-key"})).status(401)


@pytest.mark.security
@pytest.mark.tc("AUTH-009")
def test_user_cannot_read_change_or_delete_another_users_record(
    users_api, other_users_api, create_user
) -> None:
    alices_user = create_user()

    # 404 (not 403) so an attacker cannot even learn that the record exists.
    expect(other_users_api.get(alices_user.id)).status(404)
    expect(other_users_api.update(alices_user.id, {"name": "Hacked"})).status(404)
    expect(other_users_api.delete(alices_user.id)).status(404)
    expect(users_api.get(alices_user.id)).status(200).json_path("name", equals=alices_user.name)


@pytest.mark.tc("AUTH-010")
def test_users_only_see_their_own_records_in_lists(other_users_api, create_user) -> None:
    alices_user = create_user()

    bobs_view = other_users_api.list(size=100).json()["items"]

    assert alices_user.id not in [u["id"] for u in bobs_view]


@pytest.mark.tc("AUTH-011")
def test_admin_can_see_every_users_records(admin_users_api, create_user) -> None:
    alices_user = create_user()

    expect(admin_users_api.get(alices_user.id)).status(200)


@pytest.mark.security
@pytest.mark.tc("AUTH-012")
def test_normal_user_cannot_escalate_privileges(users_api, new_user, create_user) -> None:
    # mass assignment on create
    expect(users_api.create(new_user(role="admin"))).status(403)
    # role change through a full replace
    user = create_user()
    expect(
        users_api.replace(user.id, {"name": user.name, "email": user.email, "role": "admin"})
    ).status(403)
    # PATCH does not accept the role field at all
    expect(users_api.update(user.id, {"role": "admin"})).status(422)


@pytest.mark.tc("AUTH-013")
def test_admin_can_create_admin_users(admin_users_api, create_user) -> None:
    admin = create_user(api=admin_users_api, role="admin")

    assert admin.role == "admin"
