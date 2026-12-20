from pathlib import Path

import pytest
from pydantic import BaseModel

from apiframework.assertions.expect import (
    expect,
    get_path,
    load_schema,
    register_schema_dir,
    soft_assertions,
)
from tests.unit.conftest import api_response

USER_SCHEMA = {
    "type": "object",
    "required": ["id", "email"],
    "properties": {"id": {"type": "integer"}, "email": {"type": "string"}},
    "additionalProperties": False,
}


class User(BaseModel):
    id: int
    email: str


def test_passing_chain() -> None:
    resp = api_response(
        201,
        json={"id": 1, "email": "a@b.test", "tags": ["x"]},
        headers={"Content-Type": "application/json"},
    )
    (
        expect(resp)
        .status(201)
        .ok()
        .header("Content-Type", contains="JSON")
        .header("content-type", equals="application/json")
        .no_header("Server")
        .json_path("email", equals="a@b.test")
        .json_path("id", is_type=int, matches=lambda v: v > 0)
        .json_path("tags.0", equals="x")
        .json_path("secret", exists=False)
        .body_contains("a@b.test")
        .body_not_contains("password", "traceback")
        .faster_than(100)
    )


@pytest.mark.parametrize(
    ("check", "message"),
    [
        (lambda e: e.status(200), "Expected status 200, got 404"),
        (lambda e: e.ok(), "Expected 2xx"),
        (lambda e: e.header("X-Missing"), "to be present"),
        (lambda e: e.json_path("detail", equals="other"), "expected 'other'"),
        (lambda e: e.json_path("nope"), "missing"),
        (lambda e: e.json_path("detail", exists=False), "must not be present"),
        (lambda e: e.faster_than(5), "SLA is 5 ms"),
        (lambda e: e.body_not_contains("not found"), "must not contain"),
    ],
)
def test_failures_explain_what_went_wrong(check, message: str) -> None:
    resp = api_response(404, json={"detail": "Not Found"}, elapsed_ms=50)
    with pytest.raises(AssertionError, match=message) as err:
        check(expect(resp))
    assert "GET https://api.example.test/thing -> 404" in str(err.value)


def test_schema_validation_lists_every_violation() -> None:
    resp = api_response(json={"id": "1", "extra": True})
    with pytest.raises(AssertionError) as err:
        expect(resp).schema(USER_SCHEMA)
    text = str(err.value)
    assert "3 error(s)" in text
    assert "'email' is a required property" in text
    assert "at 'id'" in text


def test_schema_files_are_resolved_from_registered_dirs(tmp_path: Path) -> None:
    (tmp_path / "unit_only_schema.json").write_text(
        '{"type": "object", "required": ["id"]}', encoding="utf-8"
    )
    register_schema_dir(tmp_path)
    register_schema_dir(tmp_path)  # registering twice is harmless
    expect(api_response(json={"id": 1})).schema("unit_only_schema.json")
    with pytest.raises(FileNotFoundError):
        load_schema("missing.json")


def test_model_parsing_returns_typed_object_or_fails() -> None:
    user = expect(api_response(json={"id": 3, "email": "e"})).model(User)
    assert user.id == 3
    with pytest.raises(AssertionError, match="does not match User"):
        expect(api_response(json={"id": "x"})).model(User)


def test_non_json_body_gives_readable_error() -> None:
    with pytest.raises(AssertionError, match="Expected a JSON body"):
        api_response(text="<html>oops</html>").json()


def test_soft_assertions_collect_all_failures() -> None:
    resp = api_response(500, json={"a": 1})

    def collect_three_failures() -> None:
        with soft_assertions() as soft:
            soft.expect(resp).status(200).json_path("a", equals=2)
            soft.check(False, "custom check failed")

    with pytest.raises(AssertionError, match="3 soft assertion"):
        collect_three_failures()
    with soft_assertions() as soft:
        soft.expect(api_response(json={"a": 1})).status(200)


def test_get_path_handles_lists_and_missing() -> None:
    data = {"a": [{"b": 1}, {"b": 2}]}
    assert get_path(data, "a.1.b") == 2
    assert get_path(data, "a.-1.b") == 2
    assert get_path(data, "a.5.b") is not None
    assert get_path(data, "") == data


def test_schema_resolves_relative_refs_to_sibling_files(tmp_path: Path) -> None:
    import json  # noqa: PLC0415

    (tmp_path / "item.json").write_text(
        json.dumps(
            {"type": "object", "required": ["id"], "properties": {"id": {"type": "integer"}}}
        )
    )
    (tmp_path / "page.json").write_text(
        json.dumps(
            {
                "type": "object",
                "properties": {"items": {"type": "array", "items": {"$ref": "item.json"}}},
            }
        )
    )
    expect(api_response(json={"items": [{"id": 1}]})).schema(tmp_path / "page.json")
    with pytest.raises(AssertionError, match=r"at 'items.0.id'"):
        expect(api_response(json={"items": [{"id": "x"}]})).schema(tmp_path / "page.json")


def test_schema_refuses_remote_refs() -> None:
    remote = {"$ref": "https://example.test/schema.json"}
    with pytest.raises(Exception, match=r"Unresolvable: https://example\.test"):
        expect(api_response(json={})).schema(remote)
