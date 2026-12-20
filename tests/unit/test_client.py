import httpx
import pytest

from apiframework.core.client import CORRELATION_HEADER
from apiframework.core.errors import FrameworkError
from apiframework.serializers.codecs import XML
from tests.unit.conftest import Recorder


def test_request_uses_base_url_default_headers_and_correlation_id(make_client) -> None:
    rec = Recorder(httpx.Response(200, json={"ok": True}))
    client = make_client(rec, headers={"Accept": "application/json"})
    resp = client.get("/items", params={"page": 2})
    sent = rec.requests[0]
    assert str(sent.url) == "https://api.example.test/items?page=2"
    assert sent.headers["Accept"] == "application/json"
    assert len(sent.headers[CORRELATION_HEADER]) == 32
    assert resp.status_code == 200
    assert resp.json() == {"ok": True}
    assert resp.attempts == 1
    assert resp.elapsed_ms >= 0
    assert "GET https://api.example.test/items?page=2 -> 200" in str(resp)


def test_get_is_retried_on_503_then_succeeds(make_client, sleeps) -> None:
    rec = Recorder(httpx.Response(503), httpx.Response(503), httpx.Response(200))
    resp = make_client(rec).get("/flaky")
    assert resp.status_code == 200
    assert resp.attempts == 3
    assert sleeps == [0.1, 0.2]


def test_post_is_not_retried_on_503_to_avoid_duplicates(make_client, sleeps) -> None:
    rec = Recorder(httpx.Response(503), httpx.Response(200))
    resp = make_client(rec).post("/orders", json={"a": 1})
    assert resp.status_code == 503
    assert len(rec.requests) == 1
    assert sleeps == []


def test_post_is_retried_on_429_honouring_retry_after(make_client, sleeps) -> None:
    rec = Recorder(httpx.Response(429, headers={"Retry-After": "1"}), httpx.Response(201))
    resp = make_client(rec).post("/orders", json={})
    assert resp.status_code == 201
    assert sleeps == [1.0]


def test_retry_can_be_disabled_per_request(make_client) -> None:
    rec = Recorder(httpx.Response(503), httpx.Response(200))
    assert make_client(rec).get("/x", retry=False).status_code == 503


def test_transport_error_retried_for_get_and_raised_for_post(make_client, sleeps) -> None:
    ok = Recorder(httpx.ConnectError("down"), httpx.Response(200))
    assert make_client(ok).get("/x").status_code == 200
    failing = Recorder(httpx.ConnectError("down"))
    with pytest.raises(httpx.ConnectError):
        make_client(failing).post("/x", json={})
    assert len(failing.requests) == 1


def test_body_encodings(make_client) -> None:
    rec = Recorder(httpx.Response(200))
    client = make_client(rec)
    client.post("/xml", body={"order": {"id": 1}}, content_type=XML)
    client.post("/raw", content=b"{not json", headers={"Content-Type": "application/json"})
    client.post("/upload", files={"file": ("a.txt", b"hello", "text/plain")})
    xml_req, raw_req, upload_req = rec.requests
    assert xml_req.headers["Content-Type"] == XML
    assert b"<id>1</id>" in xml_req.content
    assert raw_req.content == b"{not json"
    assert upload_req.headers["Content-Type"].startswith("multipart/form-data")


def test_body_without_content_type_is_a_usage_error(make_client) -> None:
    with pytest.raises(ValueError, match="content_type"):
        make_client(Recorder(httpx.Response(200))).post("/x", body={"a": 1})


def test_unknown_content_type_is_rejected(make_client) -> None:
    with pytest.raises(FrameworkError, match="No encoder"):
        make_client(Recorder(httpx.Response(200))).post(
            "/x", body="a", content_type="application/yaml"
        )


def test_per_request_auth_overrides_client_default(make_client) -> None:
    rec = Recorder(httpx.Response(200))
    client = make_client(rec, auth=httpx.BasicAuth("a", "b"))
    client.get("/x", auth=httpx.BasicAuth("c", "d"))
    client.get("/y")
    assert rec.requests[0].headers["Authorization"] != rec.requests[1].headers["Authorization"]


def test_every_request_has_a_timeout(make_client) -> None:
    rec = Recorder(httpx.Response(200))
    client = make_client(rec, timeout_s=3)
    client.get("/default")
    client.get("/override", timeout=1)
    assert rec.requests[0].extensions["timeout"]["read"] == 3
    assert rec.requests[1].extensions["timeout"]["read"] == 1


def test_all_verbs_and_context_manager(make_client) -> None:
    rec = Recorder(httpx.Response(204))
    with make_client(rec) as client:
        for verb in ("get", "post", "put", "patch", "delete", "head", "options"):
            getattr(client, verb)("/r")
    assert [r.method for r in rec.requests] == [
        "GET",
        "POST",
        "PUT",
        "PATCH",
        "DELETE",
        "HEAD",
        "OPTIONS",
    ]


def test_min_interval_throttles_consecutive_requests(make_client, sleeps: list[float]) -> None:
    client = make_client(lambda r: httpx.Response(200), min_interval_s=30)
    client.get("/a")
    client.get("/b")
    assert len(sleeps) == 1
    assert 29 < sleeps[0] <= 30


def test_no_throttle_by_default(make_client, sleeps: list[float]) -> None:
    client = make_client(lambda r: httpx.Response(200))
    client.get("/a")
    client.get("/b")
    assert sleeps == []
