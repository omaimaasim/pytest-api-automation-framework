"""Run the fake API in a background thread on a free local port."""

from __future__ import annotations

import socket
import threading
from types import TracebackType
from typing import Self

import httpx
import uvicorn

from apiframework.utils.polling import wait_until
from tests.fake_api.app.main import create_app


def _free_port() -> int:
    with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as sock:
        sock.bind(("127.0.0.1", 0))
        port: int = sock.getsockname()[1]
        return port


class FakeApiServer:
    def __init__(self, port: int | None = None) -> None:
        self.port = port or _free_port()
        config = uvicorn.Config(
            create_app(), host="127.0.0.1", port=self.port, log_level="warning", lifespan="off"
        )
        self._server = uvicorn.Server(config)
        self._thread = threading.Thread(target=self._server.run, daemon=True)

    @property
    def url(self) -> str:
        return f"http://127.0.0.1:{self.port}"

    def _is_up(self) -> bool:
        try:
            return httpx.get(f"{self.url}/health", timeout=1).status_code == 200
        except httpx.HTTPError:
            return False

    def start(self) -> Self:
        self._thread.start()
        wait_until(
            self._is_up, bool, timeout_s=15, interval_s=0.05, description="fake API to start"
        )
        return self

    def stop(self) -> None:
        self._server.should_exit = True
        self._thread.join(timeout=10)

    def __enter__(self) -> Self:
        return self.start()

    def __exit__(
        self,
        exc_type: type[BaseException] | None,
        exc: BaseException | None,
        tb: TracebackType | None,
    ) -> None:
        self.stop()


if __name__ == "__main__":  # manual exploration: uv run python -m tests.fake_api.app.server
    with FakeApiServer(port=8765) as server:
        print(f"Fake API running at {server.url} (Ctrl+C to stop)")
        threading.Event().wait()
