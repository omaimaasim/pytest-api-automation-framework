"""HttpClient: the single place where HTTP requests are sent.

Everything cross-cutting lives here so tests and service classes never repeat it:
base URL, default headers, timeouts, auth, safe retries, correlation IDs,
response timing, masked logging and report attachments.
"""

from __future__ import annotations

import time
import uuid
from collections.abc import Mapping
from types import TracebackType
from typing import Any, Self

import httpx

from apiframework.config.settings import ServiceConfig
from apiframework.core.logging import get_logger
from apiframework.core.masking import mask_headers, mask_url
from apiframework.core.response import ApiResponse
from apiframework.core.retry import NO_RETRY, RetryPolicy
from apiframework.reporting.attachments import attach_exchange
from apiframework.serializers.codecs import JSON, encode

log = get_logger("http")

CORRELATION_HEADER = "X-Request-ID"

FileSpec = Mapping[str, Any]


class HttpClient:
    """One client per (service, identity). Thread-safe for use in one pytest worker."""

    def __init__(
        self,
        config: ServiceConfig,
        auth: httpx.Auth | None = None,
        retry: RetryPolicy | None = None,
        transport: httpx.BaseTransport | None = None,
        attach_to_report: bool = True,
    ) -> None:
        self.config = config
        self.retry = retry or RetryPolicy(
            max_retries=config.max_retries,
            backoff_s=config.backoff_s,
            max_retry_after_s=config.max_retry_after_s,
        )
        self._attach = attach_to_report
        self._last_sent: float | None = None
        cert: str | tuple[str, str] | None = None
        if config.client_cert:  # mTLS
            cert = (
                (config.client_cert, config.client_key) if config.client_key else config.client_cert
            )
        self._client = httpx.Client(
            base_url=config.base_url,
            headers=config.headers,
            timeout=config.timeout_s,
            verify=config.verify_ssl,
            cert=cert,  # mTLS client certificate, if configured
            auth=auth,
            transport=transport,
            follow_redirects=False,
        )

    # ------------------------------------------------------------------ verbs
    def get(self, path: str, **kwargs: Any) -> ApiResponse:
        return self.request("GET", path, **kwargs)

    def post(self, path: str, **kwargs: Any) -> ApiResponse:
        return self.request("POST", path, **kwargs)

    def put(self, path: str, **kwargs: Any) -> ApiResponse:
        return self.request("PUT", path, **kwargs)

    def patch(self, path: str, **kwargs: Any) -> ApiResponse:
        return self.request("PATCH", path, **kwargs)

    def delete(self, path: str, **kwargs: Any) -> ApiResponse:
        return self.request("DELETE", path, **kwargs)

    def head(self, path: str, **kwargs: Any) -> ApiResponse:
        return self.request("HEAD", path, **kwargs)

    def options(self, path: str, **kwargs: Any) -> ApiResponse:
        return self.request("OPTIONS", path, **kwargs)

    # ------------------------------------------------------------------ core
    def request(
        self,
        method: str,
        path: str,
        *,
        params: Mapping[str, Any] | None = None,
        json: Any = None,
        body: Any = None,
        content_type: str | None = None,
        content: bytes | str | None = None,
        files: FileSpec | None = None,
        data: Mapping[str, Any] | None = None,
        headers: Mapping[str, str] | None = None,
        timeout: float | None = None,
        retry: bool = True,
        auth: httpx.Auth | None = None,
    ) -> ApiResponse:
        """Send a request.

        Body options (use one): ``json=`` for JSON, ``body=`` + ``content_type=`` for any
        registered format (XML, form, text, bytes), ``content=`` for raw bytes exactly as
        given (e.g. malformed JSON in negative tests), ``files=``/``data=`` for multipart.
        """
        request_headers = {CORRELATION_HEADER: uuid.uuid4().hex}
        if headers:
            request_headers.update(headers)
        if json is not None:
            body, content_type = json, JSON
        if body is not None:
            if content_type is None:
                raise ValueError("content_type is required when body= is used")
            content = encode(body, content_type)
        if content_type is not None and not any(
            k.lower() == "content-type" for k in request_headers
        ):
            request_headers["Content-Type"] = content_type

        request = self._client.build_request(
            method.upper(),
            path,
            params=params,
            content=content,
            files=files,
            data=data,
            headers=request_headers,
            timeout=timeout if timeout is not None else self.config.timeout_s,
        )
        return self._send_with_retries(request, self.retry if retry else NO_RETRY, auth)

    def _send_with_retries(
        self, request: httpx.Request, policy: RetryPolicy, auth: httpx.Auth | None
    ) -> ApiResponse:
        attempt = 0
        while True:
            self._throttle()
            self._log_request(request, attempt)
            started = time.perf_counter()
            try:
                # Explicit per-request auth wins; otherwise the client's default auth applies.
                raw = (
                    self._client.send(request, auth=auth)
                    if auth is not None
                    else self._client.send(request)
                )
            except httpx.TransportError as exc:
                delay = policy.delay_after_error(attempt, request.method, exc)
                if delay is None:
                    log.error(  # noqa: TRY400 - the exception is re-raised with its traceback
                        "%s %s failed: %s", request.method, mask_url(str(request.url)), exc
                    )
                    raise
                log.warning(
                    "Transport error (%s); retrying in %.2fs", exc.__class__.__name__, delay
                )
                policy.sleep(delay)
                attempt += 1
                continue
            elapsed_ms = (time.perf_counter() - started) * 1000
            delay = policy.delay_after_response(attempt, request.method, raw)
            if delay is None:
                response = ApiResponse(
                    raw, elapsed_ms, attempts=attempt + 1, service=self.config.name
                )
                self._log_response(response)
                if self._attach:
                    attach_exchange(response)
                return response
            log.warning(
                "%s %s -> %s; retrying in %.2fs",
                request.method,
                request.url.path,
                raw.status_code,
                delay,
            )
            raw.close()
            policy.sleep(delay)
            attempt += 1

    # ------------------------------------------------------------------ logging
    def _throttle(self) -> None:
        """Keep at least ``min_interval_s`` between two requests of this client."""
        interval = self.config.min_interval_s
        now = time.monotonic()
        if interval and self._last_sent is not None:
            wait = self._last_sent + interval - now
            if wait > 0:
                self.retry.sleep(wait)
                now += wait
        self._last_sent = now

    @staticmethod
    def _log_request(request: httpx.Request, attempt: int) -> None:
        log.info(
            "-> %s %s%s",
            request.method,
            mask_url(str(request.url)),
            f" (retry {attempt})" if attempt else "",
        )
        log.debug("   headers: %s", mask_headers(dict(request.headers)))

    @staticmethod
    def _log_response(response: ApiResponse) -> None:
        log.info("<- %s", response)
        log.debug("   headers: %s", mask_headers(dict(response.headers)))

    # ------------------------------------------------------------------ lifecycle
    def close(self) -> None:
        self._client.close()

    def __enter__(self) -> Self:
        return self

    def __exit__(
        self,
        exc_type: type[BaseException] | None,
        exc: BaseException | None,
        tb: TracebackType | None,
    ) -> None:
        self.close()
