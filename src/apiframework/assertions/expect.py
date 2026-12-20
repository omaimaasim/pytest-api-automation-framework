"""Readable, fluent assertions for API responses.

    expect(resp).status(201).header("Content-Type", contains="json") \\
        .json_path("email", equals=user.email).schema("user.json").faster_than(800)

Every failure message includes the request line and a body preview, so the
report explains the failure without re-running the test.
"""

from __future__ import annotations

import json
from collections.abc import Callable, Iterator
from contextlib import contextmanager
from pathlib import Path
from typing import Any, Self
from urllib.parse import unquote, urlparse

from jsonschema import Draft202012Validator
from pydantic import BaseModel, ValidationError
from referencing import Registry, Resource
from referencing.jsonschema import DRAFT202012

from apiframework.core.response import ApiResponse

_MISSING = object()
_SCHEMA_DIRS: list[Path] = []


def register_schema_dir(path: Path) -> None:
    """Directory searched for schema file names passed to ``.schema("x.json")``."""
    if path not in _SCHEMA_DIRS:
        _SCHEMA_DIRS.append(path)


def _retrieve_local(uri: str) -> Resource[Any]:
    """Resolve ``$ref`` to local schema files only (never over the network)."""
    parsed = urlparse(uri)
    if parsed.scheme != "file":
        raise FileNotFoundError(f"Only local schema references are allowed, got {uri!r}")
    contents = json.loads(Path(unquote(parsed.path)).read_text(encoding="utf-8"))
    return Resource.from_contents(contents, default_specification=DRAFT202012)


_REGISTRY: Registry[Any] = Registry(retrieve=_retrieve_local)  # type: ignore[call-arg]


def load_schema(schema: str | Path | dict[str, Any]) -> dict[str, Any]:
    if isinstance(schema, dict):
        return schema
    candidate = Path(schema)
    paths = (
        [candidate]
        if candidate.is_absolute()
        else [d / candidate for d in _SCHEMA_DIRS] + [candidate]
    )
    for path in paths:
        if path.is_file():
            loaded: dict[str, Any] = json.loads(path.read_text(encoding="utf-8"))
            # A file-based $id lets relative "$ref": "other.json" resolve next to this file.
            loaded.setdefault("$id", path.resolve().as_uri())
            return loaded
    raise FileNotFoundError(f"Schema '{schema}' not found in {[str(d) for d in _SCHEMA_DIRS]}")


def get_path(data: Any, path: str) -> Any:
    """Dotted path lookup: ``"items.0.sku"``. Returns a sentinel when missing."""
    current = data
    for part in path.split(".") if path else []:
        if isinstance(current, dict) and part in current:
            current = current[part]
        elif (
            isinstance(current, list)
            and part.lstrip("-").isdigit()
            and -len(current) <= int(part) < len(current)
        ):
            current = current[int(part)]
        else:
            return _MISSING
    return current


class ResponseExpectation:
    def __init__(self, response: ApiResponse, collector: list[str] | None = None) -> None:
        self.response = response
        self._collector = collector  # set when used inside soft_assertions()

    # ------------------------------------------------------------------ helpers
    def _fail(self, message: str) -> None:
        full = f"{message}\n  request: {self.response}\n  body: {self.response.text[:800]!r}"
        if self._collector is not None:
            self._collector.append(full)
        else:
            raise AssertionError(full)

    def _check(self, condition: bool, message: str) -> Self:
        if not condition:
            self._fail(message)
        return self

    # ------------------------------------------------------------------ status / headers / time
    def status(self, *expected: int) -> Self:
        return self._check(
            self.response.status_code in expected,
            f"Expected status {' or '.join(map(str, expected))}, got {self.response.status_code}",
        )

    def ok(self) -> Self:
        return self._check(
            200 <= self.response.status_code < 300, f"Expected 2xx, got {self.response.status_code}"
        )

    def header(self, name: str, equals: str | None = None, contains: str | None = None) -> Self:
        value = self.response.headers.get(name)
        if value is None:
            return self._check(False, f"Expected header '{name}' to be present")
        if equals is not None:
            self._check(value == equals, f"Header '{name}': expected {equals!r}, got {value!r}")
        if contains is not None:
            self._check(
                contains.lower() in value.lower(),
                f"Header '{name}': expected to contain {contains!r}, got {value!r}",
            )
        return self

    def no_header(self, name: str) -> Self:
        return self._check(
            name not in self.response.headers, f"Header '{name}' must not be present"
        )

    def faster_than(self, max_ms: float) -> Self:
        return self._check(
            self.response.elapsed_ms <= max_ms,
            f"Response took {self.response.elapsed_ms:.0f} ms, SLA is {max_ms:.0f} ms",
        )

    # ------------------------------------------------------------------ body
    def json_path(
        self,
        path: str,
        *,
        equals: Any = _MISSING,
        matches: Callable[[Any], bool] | None = None,
        is_type: type | tuple[type, ...] | None = None,
        exists: bool | None = None,
    ) -> Self:
        value = get_path(self.response.json(), path)
        if exists is not None:
            self._check(
                (value is not _MISSING) == exists,
                f"Field '{path}' {'missing' if exists else 'must not be present'}",
            )
            if not exists:
                return self
        if value is _MISSING:
            return self._check(False, f"Field '{path}' is missing")
        if equals is not _MISSING:
            self._check(value == equals, f"Field '{path}': expected {equals!r}, got {value!r}")
        if is_type is not None:
            self._check(
                isinstance(value, is_type),
                f"Field '{path}': expected type {is_type}, got {type(value).__name__}",
            )
        if matches is not None:
            self._check(
                bool(matches(value)),
                f"Field '{path}': value {value!r} does not satisfy the condition",
            )
        return self

    def body_contains(self, text: str) -> Self:
        return self._check(text in self.response.text, f"Body does not contain {text!r}")

    def body_not_contains(self, *texts: str) -> Self:
        for text in texts:
            self._check(
                text.lower() not in self.response.text.lower(), f"Body must not contain {text!r}"
            )
        return self

    def schema(self, schema: str | Path | dict[str, Any]) -> Self:
        """Validate the JSON body against a JSON Schema (draft 2020-12). All violations
        are listed, not just the first."""
        validator = Draft202012Validator(load_schema(schema), registry=_REGISTRY)
        errors = sorted(validator.iter_errors(self.response.json()), key=lambda e: list(e.path))
        if errors:
            details = "\n".join(
                f"  - at '{'.'.join(map(str, e.path)) or '<root>'}': {e.message}" for e in errors
            )
            self._fail(f"Schema validation failed ({len(errors)} error(s)):\n{details}")
        return self

    def model[M: BaseModel](self, model: type[M]) -> M:
        """Parse the body into a pydantic model (strict contract check) and return it."""
        try:
            return model.model_validate(self.response.json())
        except ValidationError as exc:
            raise AssertionError(
                f"Body does not match {model.__name__}:\n{exc}\n  request: {self.response}"
            ) from exc


def expect(response: ApiResponse) -> ResponseExpectation:
    return ResponseExpectation(response)


class SoftAssertions:
    """Collects several failures and reports them together at the end of the block."""

    def __init__(self) -> None:
        self.failures: list[str] = []

    def expect(self, response: ApiResponse) -> ResponseExpectation:
        return ResponseExpectation(response, collector=self.failures)

    def check(self, condition: bool, message: str) -> None:
        if not condition:
            self.failures.append(message)


@contextmanager
def soft_assertions() -> Iterator[SoftAssertions]:
    soft = SoftAssertions()
    yield soft
    if soft.failures:
        numbered = "\n".join(f"{i}. {f}" for i, f in enumerate(soft.failures, 1))
        raise AssertionError(f"{len(soft.failures)} soft assertion(s) failed:\n{numbered}")
