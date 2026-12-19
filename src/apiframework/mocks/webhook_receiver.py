"""A tiny local HTTP server that captures webhook/callback calls.

with WebhookReceiver() as hook:
    api.pay(order_id, callback_url=hook.url)
    event = hook.wait_for(lambda e: e.body["order_id"] == order_id)
"""

from __future__ import annotations

import json
import threading
from collections.abc import Callable
from dataclasses import dataclass
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from types import TracebackType
from typing import Any, Self

from apiframework.utils.polling import wait_until


@dataclass(frozen=True)
class ReceivedCall:
    method: str
    path: str
    headers: dict[str, str]
    raw_body: bytes

    @property
    def body(self) -> Any:
        try:
            return json.loads(self.raw_body or b"null")
        except ValueError:
            return self.raw_body.decode("utf-8", errors="replace")


class WebhookReceiver:
    def __init__(self, host: str = "127.0.0.1", port: int = 0, response_status: int = 200) -> None:
        self.calls: list[ReceivedCall] = []
        self._lock = threading.Lock()
        receiver = self

        class _Handler(BaseHTTPRequestHandler):
            def _capture(self) -> None:
                length = int(self.headers.get("Content-Length", 0))
                call = ReceivedCall(
                    self.command, self.path, dict(self.headers), self.rfile.read(length)
                )
                with receiver._lock:
                    receiver.calls.append(call)
                self.send_response(response_status)
                self.end_headers()

            do_POST = do_PUT = do_PATCH = _capture  # noqa: N815

            def log_message(self, format: str, *args: Any) -> None:
                return  # keep test output clean

        self._server = ThreadingHTTPServer((host, port), _Handler)
        self._thread = threading.Thread(target=self._server.serve_forever, daemon=True)

    @property
    def url(self) -> str:
        host, port = self._server.server_address[:2]
        return f"http://{host!s}:{port}"

    def start(self) -> Self:
        self._thread.start()
        return self

    def stop(self) -> None:
        self._server.shutdown()
        self._server.server_close()

    def received(self) -> list[ReceivedCall]:
        with self._lock:
            return list(self.calls)

    def wait_for(
        self, predicate: Callable[[ReceivedCall], bool] = lambda _c: True, timeout_s: float = 10.0
    ) -> ReceivedCall:
        matches = wait_until(
            lambda: [c for c in self.received() if predicate(c)],
            bool,
            timeout_s=timeout_s,
            interval_s=0.05,
            description="a matching webhook call",
        )
        return matches[0]

    def __enter__(self) -> Self:
        return self.start()

    def __exit__(
        self,
        exc_type: type[BaseException] | None,
        exc: BaseException | None,
        tb: TracebackType | None,
    ) -> None:
        self.stop()
