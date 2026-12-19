import httpx
import pytest

from apiframework.config.settings import AuthConfig, EnvironmentConfig
from apiframework.core.adapters.extensions import NotImplementedProtocolClient
from apiframework.core.adapters.graphql import GraphQLClient
from apiframework.core.errors import EnvironmentUnavailableError
from apiframework.core.factory import ClientFactory
from apiframework.core.service import BaseService
from apiframework.reporting.categories import write_categories, write_environment
from apiframework.reporting.health import check_service
from tests.unit.conftest import Recorder, make_config


def test_graphql_client_splits_data_and_errors(make_client) -> None:
    rec = Recorder(
        httpx.Response(200, json={"data": {"user": {"id": 1}}}),
        httpx.Response(200, json={"data": None, "errors": [{"message": "not found"}]}),
        httpx.Response(200, json=["unexpected"]),
    )
    gql = GraphQLClient(make_client(rec))
    ok = gql.execute("query($id: Int!) { user(id: $id) { id } }", {"id": 1}, operation_name="Q")
    assert ok.ok
    assert ok.data == {"user": {"id": 1}}
    sent = rec.requests[0]
    assert sent.url.path == "/graphql"
    assert b'"operationName": "Q"' in sent.content
    bad = gql.execute("{ user(id: 2) { id } }")
    assert not bad.ok
    assert bad.error_messages() == ["not found"]
    weird = gql.execute("{ x }")
    assert weird.data is None
    assert weird.errors == []


def test_unimplemented_protocols_fail_loudly() -> None:
    with pytest.raises(NotImplementedError, match="'grpc' protocol adapter"):
        NotImplementedProtocolClient("grpc").call("Method", {})


def test_client_factory_caches_per_service_and_role() -> None:
    env = EnvironmentConfig(
        name="t",
        services={
            "svc": make_config(
                roles={"admin": AuthConfig(type="basic", username="a", password="b")}
            )
        },
    )
    factory = ClientFactory(env)
    assert factory.rest("svc") is factory.rest("svc")
    assert factory.rest("svc", "admin") is not factory.rest("svc")
    assert factory.graphql("svc").http is factory.rest("svc")
    factory.close()


def test_base_service_builds_paths() -> None:
    class Orders(BaseService):
        resource = "/orders/"

    assert Orders(client=None).path(5, "pay") == "/orders/5/pay"  # type: ignore[arg-type]
    assert Orders(client=None).path() == "/orders"  # type: ignore[arg-type]


@pytest.mark.parametrize(
    ("handler", "error"),
    [
        (lambda r: httpx.Response(200), None),
        (lambda r: httpx.Response(404), None),
        (lambda r: httpx.Response(503), "returned HTTP 503"),
    ],
)
def test_health_check_statuses(handler, error) -> None:
    config = make_config(health_path="/health")
    if error is None:
        check_service(config, transport=httpx.MockTransport(handler))
    else:
        with pytest.raises(EnvironmentUnavailableError, match=error):
            check_service(config, transport=httpx.MockTransport(handler))


def test_health_check_unreachable_and_skipped_without_path() -> None:
    def down(request: httpx.Request) -> httpx.Response:
        raise httpx.ConnectError("refused")

    with pytest.raises(EnvironmentUnavailableError, match="unreachable"):
        check_service(make_config(health_path="/health"), transport=httpx.MockTransport(down))
    check_service(make_config(), transport=httpx.MockTransport(down))  # no health_path: skipped


def test_allure_categories_and_environment_files(tmp_path) -> None:
    write_categories(tmp_path)
    write_environment(tmp_path, {"Environment": "local"})
    assert "Product defects" in (tmp_path / "categories.json").read_text()
    assert (tmp_path / "environment.properties").read_text() == "Environment=local\n"
