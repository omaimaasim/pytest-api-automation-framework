"""Pre-flight health check: stop early with a clear message when a service is down,
instead of reporting hundreds of misleading red tests."""

from __future__ import annotations

import httpx

from apiframework.config.settings import ServiceConfig
from apiframework.core.errors import EnvironmentUnavailableError

_SERVER_ERROR = 500


def check_service(config: ServiceConfig, transport: httpx.BaseTransport | None = None) -> None:
    """Raise EnvironmentUnavailableError if the service's health endpoint is not usable.
    Services without ``health_path`` are skipped."""
    if not config.health_path:
        return
    url = config.base_url.rstrip("/") + "/" + config.health_path.lstrip("/")
    try:
        with httpx.Client(
            timeout=min(config.timeout_s, 10.0), verify=config.verify_ssl, transport=transport
        ) as client:
            response = client.get(url)
    except httpx.HTTPError as exc:
        raise EnvironmentUnavailableError(
            f"Service '{config.name}' is unreachable at {url}: {type(exc).__name__}: {exc}"
        ) from exc
    if response.status_code >= _SERVER_ERROR:
        raise EnvironmentUnavailableError(
            f"Service '{config.name}' health check failed: "
            f"{url} returned HTTP {response.status_code}"
        )
