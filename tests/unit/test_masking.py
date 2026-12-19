import httpx

from apiframework.core.curl import to_curl
from apiframework.core.masking import MASK, mask_data, mask_headers, mask_text, mask_url


def test_sensitive_headers_are_masked_case_insensitively() -> None:
    masked = mask_headers({"Authorization": "Bearer x", "X-API-Key": "k", "Accept": "json"})
    assert masked == {"Authorization": MASK, "X-API-Key": MASK, "Accept": "json"}


def test_nested_json_secrets_are_masked() -> None:
    data = {"user": {"email": "a@b.c", "password": "p"}, "items": [{"token": "t", "n": 1}]}
    assert mask_data(data) == {
        "user": {"email": "a@b.c", "password": MASK},
        "items": [{"token": MASK, "n": 1}],
    }


def test_text_bodies_are_masked_structurally_or_by_pattern() -> None:
    assert MASK in mask_text('{"access_token": "abc", "ok": true}')
    assert "abc" not in mask_text('{"access_token": "abc"}')
    assert mask_text("username=u&password=secret1") == f"username=u&password={MASK}"


def test_query_string_secrets_are_masked() -> None:
    url = mask_url("https://x.test/p?api_key=abc&page=2")
    assert "abc" not in url
    assert "page=2" in url
    assert mask_url("https://x.test/p") == "https://x.test/p"


def test_curl_masks_secrets_and_summarises_binary_and_multipart() -> None:
    req = httpx.Request(
        "POST",
        "https://x.test/login",
        json={"username": "u", "password": "p"},
        headers={"Authorization": "Bearer secret"},
    )
    curl = to_curl(req)
    assert curl.startswith("curl -X POST")
    assert "secret" not in curl
    assert '"p"' not in curl
    assert MASK in curl
    binary = httpx.Request("POST", "https://x.test/f", content=b"\xff\xfe\x00")
    assert "<binary body" in to_curl(binary)
    multipart = httpx.Request("POST", "https://x.test/f", files={"file": ("a.txt", b"hi")})
    assert "<multipart body" in to_curl(multipart)
