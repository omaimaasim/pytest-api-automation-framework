"""GraphQL protocol adapter, built on the same HttpClient (auth, retries, logging)."""

from __future__ import annotations

from dataclasses import dataclass
from typing import Any

from apiframework.core.client import HttpClient
from apiframework.core.response import ApiResponse


@dataclass(frozen=True)
class GraphQLResponse:
    http: ApiResponse
    data: dict[str, Any] | None
    errors: list[dict[str, Any]]

    @property
    def ok(self) -> bool:
        return self.http.status_code == 200 and not self.errors

    def error_messages(self) -> list[str]:
        return [str(e.get("message", e)) for e in self.errors]


class GraphQLClient:
    """``execute()`` posts a query and splits ``data`` / ``errors``. GraphQL usually
    answers 200 even on errors, so tests must check ``errors`` explicitly."""

    def __init__(self, http: HttpClient, path: str = "/graphql") -> None:
        self.http = http
        self.path = path

    def execute(
        self,
        query: str,
        variables: dict[str, Any] | None = None,
        operation_name: str | None = None,
        **request_kwargs: Any,
    ) -> GraphQLResponse:
        payload: dict[str, Any] = {"query": query}
        if variables is not None:
            payload["variables"] = variables
        if operation_name is not None:
            payload["operationName"] = operation_name
        # GraphQL POSTs are not idempotent in general: never auto-retry on 5xx.
        response = self.http.post(self.path, json=payload, **request_kwargs)
        body = response.json() if response.content else {}
        if not isinstance(body, dict):
            body = {}
        data = body.get("data")
        errors = body.get("errors") or []
        return GraphQLResponse(http=response, data=data, errors=list(errors))
