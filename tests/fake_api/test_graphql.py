"""GraphQL through the same framework (auth, logging, reporting). GraphQL answers
200 even for errors, so every test checks the ``errors`` list explicitly."""

from __future__ import annotations

import pytest

from apiframework.core.factory import ClientFactory

pytestmark = pytest.mark.regression

USER_QUERY = "query GetUser($id: Int!) { user(id: $id) { id name email role } }"
CREATE_MUTATION = (
    "mutation Create($name: String!, $email: String!) "
    "{ createUser(name: $name, email: $email) { id email } }"
)


@pytest.fixture(scope="module")
def gql(clients: ClientFactory):
    return clients.graphql("fake_graphql")


@pytest.mark.smoke
@pytest.mark.tc("GQL-001")
def test_query_returns_a_user_created_over_rest(gql, create_user) -> None:
    user = create_user()

    result = gql.execute(USER_QUERY, {"id": user.id}, operation_name="GetUser")

    assert result.ok, result.error_messages()
    assert result.data == {
        "user": {"id": user.id, "name": user.name, "email": user.email, "role": "user"}
    }


@pytest.mark.tc("GQL-002")
def test_mutation_creates_a_user_visible_over_rest(gql, users_api, data, cleanup) -> None:
    email = data.unique_email()

    result = gql.execute(CREATE_MUTATION, {"name": "Graph User", "email": email})

    assert result.ok, result.error_messages()
    user_id = result.data["createUser"]["id"]
    cleanup.add(f"user {user_id}", lambda: users_api.delete(user_id))
    assert users_api.get(user_id).json()["email"] == email


@pytest.mark.negative
@pytest.mark.tc("GQL-N01")
def test_mutation_applies_the_same_validation_as_rest(gql) -> None:
    result = gql.execute(CREATE_MUTATION, {"name": "X", "email": "not-an-email"})

    assert not result.ok
    assert result.data is None
    assert any("at least 2 characters" in m for m in result.error_messages())


@pytest.mark.negative
@pytest.mark.tc("GQL-N02")
def test_invalid_query_and_wrong_variable_type_are_reported_as_errors(gql) -> None:
    assert "Cannot query field 'password'" in " ".join(
        gql.execute("{ user(id: 1) { password } }").error_messages()
    )
    assert not gql.execute(USER_QUERY, {"id": "abc"}).ok


@pytest.mark.auth
@pytest.mark.tc("GQL-N03")
def test_query_without_token_returns_an_auth_error(clients: ClientFactory) -> None:
    anonymous = clients.graphql("fake_graphql", role="anonymous")

    result = anonymous.execute(USER_QUERY, {"id": 1})

    assert result.data == {"user": None}
    assert result.error_messages() == ["Missing bearer token"]


@pytest.mark.auth
@pytest.mark.tc("GQL-N04")
def test_query_cannot_read_another_users_record(clients: ClientFactory, create_user) -> None:
    alices_user = create_user()
    bob = clients.graphql("fake_graphql", role="other_user")

    assert bob.execute(USER_QUERY, {"id": alices_user.id}).data == {"user": None}
