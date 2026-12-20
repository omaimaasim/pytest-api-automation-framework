"""Authentication, protected routes, chained workflows, performance and security headers."""

from __future__ import annotations

from typing import Any

import pytest

from apiframework.assertions.expect import expect
from apiframework.auth.credentials import Credentials
from apiframework.workflows.context import ScenarioContext, Workflow
from apis.dummyjson import schema
from apis.dummyjson.models import LoginResponse
from apis.dummyjson.services import AuthApi, ProductsApi, ProtectedProductsApi

pytestmark = pytest.mark.regression


# ------------------------------------------------------------------ authentication
@pytest.mark.smoke
@pytest.mark.auth
@pytest.mark.contract
@pytest.mark.tc("DJ-AUTH-001")
def test_login_returns_the_user_and_a_token_pair(
    auth_api: AuthApi, credentials: Credentials
) -> None:
    username, password = credentials.username, credentials.password

    response = auth_api.login(username, password, expires_in_mins=5)

    expect(response).status(200).schema(schema("login.json"))
    user = expect(response).model(LoginResponse)
    assert user.username == username
    assert user.accessToken != user.refreshToken


@pytest.mark.auth
@pytest.mark.security
@pytest.mark.tc("DJ-AUTH-002")
def test_login_response_never_contains_the_password(
    auth_api: AuthApi, credentials: Credentials
) -> None:
    username, password = credentials.username, credentials.password

    response = auth_api.login(username, password, expires_in_mins=5)

    expect(response).status(200)
    # Compare first, so a failure never prints the password itself.
    password_echoed = password in response.text
    assert not password_echoed, "the login response contains the password"
    assert "password" not in response.json()


@pytest.mark.auth
@pytest.mark.tc("DJ-AUTH-003")
def test_me_returns_the_logged_in_user(
    auth_api: AuthApi, session_tokens: dict[str, str], credentials: Credentials
) -> None:
    expect(auth_api.me(session_tokens["access"])).status(200).json_path(
        "username", equals=credentials.username
    )


@pytest.mark.auth
@pytest.mark.negative
@pytest.mark.tc("DJ-AUTH-004")
@pytest.mark.parametrize(
    ("token", "message"),
    [(None, "Access Token is required"), ("not-a-jwt", "Invalid/Expired Token!")],
    ids=["no-token", "invalid-token"],
)
def test_protected_products_reject_missing_or_invalid_tokens(
    anon_protected_products_api: ProtectedProductsApi, token: str | None, message: str
) -> None:
    headers = {"Authorization": f"Bearer {token}"} if token else {}

    response = anon_protected_products_api.client.get("/auth/products/1", headers=headers)

    expect(response).status(401).schema(schema("error.json")).json_path("message", equals=message)


@pytest.mark.auth
@pytest.mark.tc("DJ-AUTH-005")
def test_protected_product_with_a_token_equals_the_public_product(
    protected_products_api: ProtectedProductsApi, catalogue: list[dict[str, Any]]
) -> None:
    expected = catalogue[0]

    response = protected_products_api.get(expected["id"])

    expect(response).status(200).schema(schema("product.json"))
    assert response.json() == expected


@pytest.mark.auth
@pytest.mark.negative
@pytest.mark.tc("DJ-AUTH-006")
def test_invalid_refresh_token_is_rejected(auth_api: AuthApi) -> None:
    response = auth_api.refresh("not-a-valid-refresh-token")

    assert response.status_code in {401, 403}, response
    expect(response).schema(schema("error.json"))


# ------------------------------------------------------------------ chained workflows
@pytest.mark.workflow
@pytest.mark.auth
@pytest.mark.tc("DJ-WF-001")
def test_session_workflow_login_use_refresh_and_use_again(
    auth_api: AuthApi, credentials: Credentials
) -> None:
    def login(ctx: ScenarioContext) -> None:
        response = auth_api.login(credentials.username, credentials.password, expires_in_mins=5)
        expect(response).status(200)
        ctx.set("access", response.json()["accessToken"])
        ctx.set("refresh", response.json()["refreshToken"])

    def use_token(ctx: ScenarioContext) -> None:
        expect(auth_api.me(ctx.require("access"))).status(200)

    def refresh(ctx: ScenarioContext) -> None:
        response = auth_api.refresh(ctx.require("refresh"), expires_in_mins=5)
        expect(response).status(200).schema(schema("refresh.json"))
        ctx.set("access", response.json()["accessToken"])

    (
        Workflow("session")
        .step("log in", login)
        .step("call /auth/me with the access token", use_token)
        .step("refresh the token pair", refresh)
        .step("call /auth/me with the new access token", use_token)
        .run()
    )


@pytest.mark.smoke
@pytest.mark.workflow
@pytest.mark.tc("DJ-WF-002")
def test_browse_workflow_category_to_product_to_search(products_api: ProductsApi) -> None:
    def pick_category(ctx: ScenarioContext) -> None:
        response = products_api.category_list()
        expect(response).status(200)
        ctx.set("slug", response.json()[-1])

    def open_category(ctx: ScenarioContext) -> None:
        response = products_api.by_category(ctx.require("slug"), limit=1)
        expect(response).status(200)
        ctx.set("product", response.json()["products"][0])

    def open_product(ctx: ScenarioContext) -> None:
        product = ctx.require("product")
        expect(products_api.get(product["id"])).status(200).json_path(
            "category", equals=ctx.require("slug")
        )

    def find_it_by_search(ctx: ScenarioContext) -> None:
        product = ctx.require("product")
        response = products_api.search(product["title"], select="title")
        expect(response).status(200)
        assert product["id"] in [p["id"] for p in response.json()["products"]]

    (
        Workflow("browse")
        .step("pick a category", pick_category)
        .step("open the category", open_category)
        .step("open its first product", open_product)
        .step("find the product by searching its title", find_it_by_search)
        .run()
    )


# ------------------------------------------------------------------ performance and security
@pytest.mark.performance
@pytest.mark.tc("DJ-PERF-001")
@pytest.mark.parametrize(
    "call",
    [
        lambda api: api.list(),
        lambda api: api.get(1),
        lambda api: api.search("phone"),
        lambda api: api.category_list(),
    ],
    ids=["list", "get", "search", "category-list"],
)
def test_key_endpoints_respond_within_the_sla(
    products_api: ProductsApi, sla_ms: int, call: Any
) -> None:
    expect(call(products_api)).status(200).faster_than(sla_ms)


@pytest.mark.performance
@pytest.mark.tc("DJ-PERF-002")
def test_delay_parameter_slows_the_response_as_documented(products_api: ProductsApi) -> None:
    response = products_api.get(1, delay=1000, select="id")

    expect(response).status(200)
    assert response.elapsed_ms >= 1000


@pytest.mark.security
@pytest.mark.tc("DJ-SEC-002")
def test_security_headers_are_present(products_api: ProductsApi) -> None:
    response = products_api.get(1, select="id")

    expect(response).status(200).header("Strict-Transport-Security", contains="max-age=").header(
        "X-Content-Type-Options", equals="nosniff"
    ).header("Content-Type", contains="application/json")


@pytest.mark.security
@pytest.mark.tc("DJ-SEC-003")
def test_errors_do_not_leak_stack_traces(products_api: ProductsApi) -> None:
    response = products_api.client.post(
        "/products/add", content=b"{broken", headers={"Content-Type": "application/json"}
    )

    expect(response).status(400).body_not_contains("node_modules").body_not_contains("at Object.")
