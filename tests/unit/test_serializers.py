import pytest

from apiframework.core.errors import FrameworkError
from apiframework.serializers.codecs import (
    BINARY,
    FORM,
    JSON,
    TEXT,
    XML,
    decode,
    encode,
    register_codec,
)


def test_json_and_vendor_json_roundtrip() -> None:
    raw = encode({"name": "Zoë", "n": 1}, JSON)
    assert decode(raw, "application/json; charset=utf-8") == {"name": "Zoë", "n": 1}
    assert decode(raw, "application/problem+json") == {"name": "Zoë", "n": 1}
    assert decode(b"", JSON) is None


def test_form_encoding() -> None:
    assert encode({"a": "1", "b": ["x", "y"]}, FORM) == b"a=1&b=x&b=y"
    with pytest.raises(FrameworkError):
        encode(["not", "a", "mapping"], FORM)


def test_xml_roundtrip_with_repeated_elements() -> None:
    body = {"order": {"id": 7, "item": [{"sku": "A"}, {"sku": "B"}], "note": None}}
    raw = encode(body, XML)
    assert raw.startswith(b"<?xml")
    assert decode(raw, XML) == {
        "order": {"id": "7", "item": [{"sku": "A"}, {"sku": "B"}], "note": None}
    }
    assert encode("<a/>", XML) == b"<a/>"
    assert encode(b"<a/>", XML) == b"<a/>"
    with pytest.raises(FrameworkError):
        encode({"a": 1, "b": 2}, XML)


def test_xml_decoder_blocks_entity_expansion_attacks() -> None:
    evil = b'<?xml version="1.0"?><!DOCTYPE x [<!ENTITY a "aaaa">]><x>&a;</x>'
    with pytest.raises(Exception, match=r"(?i)entit"):
        decode(evil, XML)


def test_text_binary_and_unknown_types() -> None:
    assert encode(5, TEXT) == b"5"
    assert decode(b"hi", "text/plain") == "hi"
    assert encode(b"\x00\x01", BINARY) == b"\x00\x01"
    with pytest.raises(FrameworkError):
        encode("str", BINARY)
    assert decode(b"\x00", "image/png") == b"\x00"
    assert decode(b"raw", None) == b"raw"


def test_custom_codec_registration() -> None:
    register_codec(
        "application/x-upper",
        lambda body: str(body).upper().encode(),
        lambda raw: raw.decode().lower(),
    )
    assert encode("abc", "application/x-upper") == b"ABC"
    assert decode(b"ABC", "application/x-upper") == "abc"
