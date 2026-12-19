"""Extension points for protocols that are not needed yet.

Each class documents the interface the rest of the framework expects. When a real
API needs one, implement it here (or in a sub-module), add the client library to
``pyproject.toml`` and register it in :class:`apiframework.core.factory.ClientFactory`.
Until then they fail loudly instead of pretending to work.
"""

from __future__ import annotations

from typing import Any, Protocol


class SoapClientProtocol(Protocol):
    """SOAP/XML over HTTP. Suggested implementation: ``zeep`` with the HttpClient's
    session settings, or HttpClient + the XML codec for simple envelopes."""

    def call(self, operation: str, **arguments: Any) -> Any: ...


class GrpcClientProtocol(Protocol):
    """gRPC. Suggested implementation: ``grpcio`` stubs generated from .proto files,
    with auth passed as call metadata and deadlines from ServiceConfig.timeout_s."""

    def call(self, method: str, request: Any, metadata: dict[str, str] | None = None) -> Any: ...


class StreamClientProtocol(Protocol):
    """WebSocket / Server-Sent Events. Suggested implementation: ``websockets`` or
    ``httpx-sse``; use apiframework.utils.polling.wait_until to wait for messages."""

    def connect(self, path: str) -> None: ...

    def send(self, message: Any) -> None: ...

    def receive(self, timeout_s: float) -> Any: ...

    def close(self) -> None: ...


class NotImplementedProtocolClient:
    """Placeholder returned for a protocol that has an interface but no implementation."""

    def __init__(self, protocol: str) -> None:
        self.protocol = protocol

    def __getattr__(self, name: str) -> Any:
        raise NotImplementedError(
            f"The '{self.protocol}' protocol adapter is an extension point and is not "
            "implemented yet. See apiframework/core/adapters/extensions.py."
        )
