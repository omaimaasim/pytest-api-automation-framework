"""Request-body encoding and response-body decoding per content type.

Add a new format by registering an encoder/decoder pair with
:func:`register_codec`; the HTTP client then supports it everywhere.
"""

from __future__ import annotations

import json
import xml.etree.ElementTree as ET  # only used to *build* XML; parsing uses defusedxml
from collections.abc import Callable, Mapping
from typing import Any
from urllib.parse import urlencode

from defusedxml import ElementTree as SafeET

from apiframework.core.errors import FrameworkError

Encoder = Callable[[Any], bytes]
Decoder = Callable[[bytes], Any]

JSON = "application/json"
FORM = "application/x-www-form-urlencoded"
XML = "application/xml"
TEXT = "text/plain"
BINARY = "application/octet-stream"


def _encode_json(body: Any) -> bytes:
    return json.dumps(body, ensure_ascii=False, default=str).encode("utf-8")


def _encode_form(body: Any) -> bytes:
    if not isinstance(body, Mapping):
        raise FrameworkError("Form bodies must be a mapping")
    return urlencode(body, doseq=True).encode("utf-8")


def _encode_xml(body: Any) -> bytes:
    if isinstance(body, str):
        return body.encode("utf-8")
    if isinstance(body, bytes):
        return body
    if not isinstance(body, Mapping) or len(body) != 1:
        raise FrameworkError("XML bodies must be a str/bytes or a dict with exactly one root key")
    ((root_name, root_value),) = body.items()
    root = ET.Element(str(root_name))
    _build_xml(root, root_value)
    xml_bytes: bytes = ET.tostring(root, encoding="utf-8", xml_declaration=True)
    return xml_bytes


def _build_xml(element: ET.Element, value: Any) -> None:
    if isinstance(value, Mapping):
        for key, child_value in value.items():
            items = child_value if isinstance(child_value, list) else [child_value]
            for item in items:
                _build_xml(ET.SubElement(element, str(key)), item)
    elif value is not None:
        element.text = str(value)


def _decode_xml(raw: bytes) -> dict[str, Any]:
    root = SafeET.fromstring(raw)
    return {root.tag: _xml_to_value(root)}


def _xml_to_value(element: ET.Element) -> Any:
    children = list(element)
    if not children:
        return element.text
    result: dict[str, Any] = {}
    for child in children:
        value = _xml_to_value(child)
        if child.tag in result:
            existing = result[child.tag]
            result[child.tag] = (
                [*existing, value] if isinstance(existing, list) else [existing, value]
            )
        else:
            result[child.tag] = value
    return result


def _encode_text(body: Any) -> bytes:
    return str(body).encode("utf-8")


def _encode_bytes(body: Any) -> bytes:
    if not isinstance(body, bytes | bytearray):
        raise FrameworkError("Binary bodies must be bytes")
    return bytes(body)


_ENCODERS: dict[str, Encoder] = {
    JSON: _encode_json,
    FORM: _encode_form,
    XML: _encode_xml,
    "text/xml": _encode_xml,
    TEXT: _encode_text,
    BINARY: _encode_bytes,
}

_DECODERS: dict[str, Decoder] = {
    JSON: lambda raw: json.loads(raw) if raw else None,
    XML: _decode_xml,
    "text/xml": _decode_xml,
    TEXT: lambda raw: raw.decode("utf-8", errors="replace"),
    "text/html": lambda raw: raw.decode("utf-8", errors="replace"),
}


def register_codec(content_type: str, encoder: Encoder | None, decoder: Decoder | None) -> None:
    """Register (or override) support for a content type."""
    if encoder:
        _ENCODERS[content_type] = encoder
    if decoder:
        _DECODERS[content_type] = decoder


def _media_type(content_type: str) -> str:
    media = content_type.split(";", 1)[0].strip().lower()
    if media.endswith("+json"):
        return JSON
    if media.endswith("+xml"):
        return XML
    return media


def encode(body: Any, content_type: str) -> bytes:
    media = _media_type(content_type)
    try:
        encoder = _ENCODERS[media]
    except KeyError:
        raise FrameworkError(f"No encoder registered for content type '{media}'") from None
    return encoder(body)


def decode(raw: bytes, content_type: str | None) -> Any:
    """Decode a response body; unknown types come back as raw bytes."""
    if not content_type:
        return raw
    decoder = _DECODERS.get(_media_type(content_type))
    return decoder(raw) if decoder else raw
