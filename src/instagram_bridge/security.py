from __future__ import annotations

import hashlib
import hmac
import ipaddress
from urllib.parse import urlparse


class MediaUrlError(ValueError):
    """Raised when a provided media URL isn't a public HTTPS resource."""


def verify_webhook_signature(body: bytes, header: str | None, app_secret: str) -> bool:
    """Constant-time verification of Meta's X-Hub-Signature-256 header."""
    if not header or not header.startswith("sha256="):
        return False
    expected = hmac.new(app_secret.encode("utf-8"), body, hashlib.sha256).hexdigest()
    provided = header.split("=", 1)[1]
    return hmac.compare_digest(expected, provided)


def _is_private_host(host: str) -> bool:
    host = host.lower()
    if host in {"localhost", "localhost.localdomain"} or host.endswith(".localhost"):
        return True
    try:
        ip = ipaddress.ip_address(host)
    except ValueError:
        return False
    return ip.is_private or ip.is_loopback or ip.is_link_local or ip.is_reserved or ip.is_multicast


def validate_public_https_url(url: str) -> str:
    """Enforce that media URLs are reachable public HTTPS resources (Meta requirement)."""
    parsed = urlparse(url)
    if parsed.scheme != "https":
        raise MediaUrlError("media_url must use https://")
    if not parsed.hostname:
        raise MediaUrlError("media_url is missing a hostname")
    if "." not in parsed.hostname and not parsed.hostname.replace(".", "").isdigit():
        raise MediaUrlError("media_url must use a public hostname (FQDN required)")
    if _is_private_host(parsed.hostname):
        raise MediaUrlError("media_url must not resolve to a private/loopback host")
    if parsed.fragment:
        raise MediaUrlError("media_url must not contain a fragment")
    return url
