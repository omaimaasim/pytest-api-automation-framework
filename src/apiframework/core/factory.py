"""ClientFactory: builds and caches one client per (service, role)."""

from __future__ import annotations

import threading

from apiframework.auth.factory import build_auth
from apiframework.auth.strategies import TokenCache
from apiframework.config.settings import EnvironmentConfig
from apiframework.core.adapters.graphql import GraphQLClient
from apiframework.core.client import HttpClient


class ClientFactory:
    def __init__(
        self, environment: EnvironmentConfig, token_cache: TokenCache | None = None
    ) -> None:
        self.environment = environment
        self.token_cache = token_cache or TokenCache()
        self._clients: dict[tuple[str, str], HttpClient] = {}
        self._lock = threading.Lock()

    def rest(self, service: str, role: str | None = None) -> HttpClient:
        """HTTP client for a service, authenticated as ``role`` (``None`` = service default,
        ``"anonymous"`` = no auth)."""
        key = (service, role or "default")
        with self._lock:
            client = self._clients.get(key)
            if client is None:
                config = self.environment.service(service)
                auth = build_auth(config.auth_for(role), config, self.token_cache)
                client = HttpClient(config, auth=auth)
                self._clients[key] = client
        return client

    def graphql(
        self, service: str, role: str | None = None, path: str = "/graphql"
    ) -> GraphQLClient:
        return GraphQLClient(self.rest(service, role), path=path)

    def close(self) -> None:
        with self._lock:
            for client in self._clients.values():
                client.close()
            self._clients.clear()
