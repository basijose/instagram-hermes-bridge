from __future__ import annotations

import hashlib
import hmac
from urllib.parse import parse_qs, urlparse

from fastapi.testclient import TestClient

from instagram_bridge.app import create_app
from instagram_bridge.config import Settings


def make_client(env: dict[str, str]) -> TestClient:
    return TestClient(create_app(Settings()))


def test_oauth_start_uses_unified_login_config_and_csrf_cookie(env: dict[str, str]) -> None:
    client = make_client(env)
    response = client.get("/instagram/tecnohilet/oauth/start", follow_redirects=False)
    assert response.status_code == 307
    parsed = urlparse(response.headers["location"])
    assert parsed.scheme == "https"
    assert parsed.netloc == "www.facebook.com"
    assert parsed.path == "/v27.0/dialog/oauth"
    query = parse_qs(parsed.query)
    assert query["client_id"] == [env["META_APP_ID"]]
    assert query["config_id"] == [env["META_CONFIG_ID"]]
    assert query["redirect_uri"] == [env["META_REDIRECT_URI"]]
    assert query["state"][0]
    assert client.cookies.get("ig_oauth_state") == query["state"][0]


def test_oauth_callback_rejects_missing_state_cookie(env: dict[str, str]) -> None:
    response = make_client(env).get("/instagram/tecnohilet/oauth/callback?code=x&state=y")
    assert response.status_code == 400
    assert response.json()["detail"] == "Invalid OAuth state"


def test_protected_endpoint_requires_api_key(env: dict[str, str]) -> None:
    response = make_client(env).get("/api/v1/status")
    assert response.status_code == 401


def test_webhook_verification(env: dict[str, str]) -> None:
    response = make_client(env).get(
        "/instagram/tecnohilet/webhook",
        params={"hub.mode": "subscribe", "hub.verify_token": env["META_WEBHOOK_VERIFY_TOKEN"], "hub.challenge": "12345"},
    )
    assert response.status_code == 200
    assert response.text == "12345"


def test_webhook_ingest_requires_signature(env: dict[str, str]) -> None:
    client = make_client(env)
    assert client.post("/instagram/tecnohilet/webhook", content=b"{}").status_code == 401
    body = b'{"object":"instagram","entry":[]}'
    signature = "sha256=" + hmac.new(env["META_APP_SECRET"].encode(), body, hashlib.sha256).hexdigest()
    response = client.post("/instagram/tecnohilet/webhook", content=body, headers={"X-Hub-Signature-256": signature})
    assert response.status_code == 202
    assert response.json()["accepted"] is True


def test_publish_rejects_private_media_url_before_graph_call(env: dict[str, str]) -> None:
    response = make_client(env).post(
        "/api/v1/media/publish",
        headers={"X-Bridge-API-Key": env["BRIDGE_API_KEY"]},
        json={"media_url": "http://localhost/a.jpg", "media_type": "IMAGE", "caption": "x"},
    )
    assert response.status_code == 422
