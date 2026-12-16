from __future__ import annotations

import hashlib
import hmac

import pytest

from instagram_bridge.security import MediaUrlError, verify_webhook_signature, validate_public_https_url


def test_webhook_signature_accepts_valid_sha256() -> None:
    body = b'{"object":"instagram"}'
    secret = "app-secret"
    signature = "sha256=" + hmac.new(secret.encode(), body, hashlib.sha256).hexdigest()
    assert verify_webhook_signature(body, signature, secret)


def test_webhook_signature_rejects_invalid_or_missing() -> None:
    assert not verify_webhook_signature(b"{}", None, "secret")
    assert not verify_webhook_signature(b"{}", "sha256=wrong", "secret")
    assert not verify_webhook_signature(b"{}", "sha1=abc", "secret")


@pytest.mark.parametrize("url", [
    "http://cdn.example.com/image.jpg",
    "https://localhost/image.jpg",
    "https://127.0.0.1/image.jpg",
    "https://10.0.0.1/image.jpg",
    "https://example.com/image.jpg#fragment",
    "ftp://example.com/image.jpg",
])
def test_media_url_rejects_non_public_https(url: str) -> None:
    with pytest.raises(MediaUrlError):
        validate_public_https_url(url)


def test_media_url_accepts_public_https_hostname() -> None:
    assert validate_public_https_url("https://cdn.example.com/media/photo.jpg?x=1") == "https://cdn.example.com/media/photo.jpg?x=1"
