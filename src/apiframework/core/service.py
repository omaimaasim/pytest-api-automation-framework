"""Base class for service objects (the API equivalent of the Page Object pattern).

A service class exposes business-readable methods (``create_user``, ``pay_order``)
and hides URLs, verbs and payload shapes. Tests talk to service classes only.
"""

from __future__ import annotations

from typing import ClassVar

from apiframework.core.client import HttpClient


class BaseService:
    #: Path prefix of the resource, e.g. "/users"
    resource: ClassVar[str] = ""

    def __init__(self, client: HttpClient) -> None:
        self.client = client

    def path(self, *parts: object) -> str:
        segments = [self.resource.strip("/"), *(str(p).strip("/") for p in parts)]
        return "/" + "/".join(s for s in segments if s)
