from __future__ import annotations

import hashlib
import hmac
from collections.abc import Iterator
from contextlib import contextmanager
from typing import Any
from urllib.parse import parse_qs, urlparse

from fastapi.testclient import TestClient

from instagram_bridge.app import create_app
from instagram_bridge.config import Settings


class RecordingGraph:
    def __init__(self, post_ids: list[str] | None = None, status: dict[str, Any] | None = None) -> None:
        self.post_ids = list(post_ids or [])
        self.status = status or {}
        self.posts: list[tuple[str, dict[str, Any]]] = []
        self.gets: list[tuple[str, dict[str, Any]]] = []
        self.deletes: list[str] = []

    async def post(self, path: str, access_token: str, data: dict[str, Any]) -> dict[str, str]:
        assert not path.endswith("/media_publish"), "prepare-only endpoint must never publish"
        self.posts.append((path, data))
        return {"id": self.post_ids.pop(0)}

    async def get(self, path: str, access_token: str, params: dict[str, Any]) -> dict[str, Any]:
        self.gets.append((path, params))
        return self.status

    async def delete(self, path: str, access_token: str) -> dict[str, bool]:
        self.deletes.append(path)
        return {"success": True}


def make_client(env: dict[str, str]) -> TestClient:
    return TestClient(create_app(Settings(_env_file=None)))


@contextmanager
def authenticated_client(env: dict[str, str], graph: RecordingGraph) -> Iterator[TestClient]:
    app = create_app(Settings(_env_file=None))
    with TestClient(app) as client:
        app.state.store.save_token(
            "instagram",
            account_id="ig-account",
            access_token="test-access-token",
            token_type="bearer",
            expires_at=None,
            scopes=["instagram_business_content_publish"],
        )
        app.state.graph = graph
        yield client


def test_oauth_start_uses_unified_login_config_and_csrf_cookie(env: dict[str, str]) -> None:
    client = make_client(env)
    response = client.get("/instagram/tecnohilet/oauth/start", follow_redirects=False)
    assert response.status_code == 307
    parsed = urlparse(response.headers["location"])
    assert parsed.scheme == "https"
    assert parsed.netloc == "www.facebook.com"
    assert parsed.path == "/v27.0/dialog/oauth"
    query = parse_qs(parsed.query)
    assert set(query) == {"client_id", "redirect_uri", "state", "response_type", "config_id"}
    assert query["client_id"] == [env["META_APP_ID"]]
    assert query["config_id"] == [env["META_CONFIG_ID"]]
    assert query["redirect_uri"] == [env["META_REDIRECT_URI"]]
    assert query["response_type"] == ["code"]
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


def test_prepare_carousel_creates_children_and_parent_without_publishing(env: dict[str, str]) -> None:
    image_urls = [
        "https://cdn.example.com/first.jpg",
        "https://cdn.example.com/second.jpg",
    ]
    graph = RecordingGraph(post_ids=["child-1", "child-2", "carousel-1"])

    with authenticated_client(env, graph) as client:
        response = client.post(
            "/api/v1/carousels/prepare",
            headers={"X-Bridge-API-Key": env["BRIDGE_API_KEY"]},
            json={"image_urls": image_urls, "caption": "Prepared, not published"},
        )

    assert response.status_code == 200
    assert response.json() == {
        "child_container_ids": ["child-1", "child-2"],
        "carousel_container_id": "carousel-1",
        "published": False,
    }
    assert graph.posts == [
        ("ig-account/media", {"image_url": image_urls[0], "is_carousel_item": True}),
        ("ig-account/media", {"image_url": image_urls[1], "is_carousel_item": True}),
        (
            "ig-account/media",
            {
                "media_type": "CAROUSEL",
                "children": "child-1,child-2",
                "caption": "Prepared, not published",
            },
        ),
    ]


def test_prepare_carousel_rejects_invalid_url_before_any_graph_call(env: dict[str, str]) -> None:
    graph = RecordingGraph(post_ids=["unexpected"])

    with authenticated_client(env, graph) as client:
        response = client.post(
            "/api/v1/carousels/prepare",
            headers={"X-Bridge-API-Key": env["BRIDGE_API_KEY"]},
            json={
                "image_urls": ["https://cdn.example.com/ok.jpg", "http://localhost/private.jpg"],
            },
        )

    assert response.status_code == 422
    assert graph.posts == []


def test_container_status_requires_container_id_and_returns_graph_status(env: dict[str, str]) -> None:
    graph = RecordingGraph(status={"id": "container-1", "status_code": "FINISHED"})

    with authenticated_client(env, graph) as client:
        missing = client.get(
            "/api/v1/containers/status",
            headers={"X-Bridge-API-Key": env["BRIDGE_API_KEY"]},
        )
        response = client.get(
            "/api/v1/containers/status",
            headers={"X-Bridge-API-Key": env["BRIDGE_API_KEY"]},
            params={"container_id": "container-1"},
        )

    assert missing.status_code == 422
    assert response.status_code == 200
    assert response.json() == {"id": "container-1", "status_code": "FINISHED"}
    assert graph.gets == [("container-1", {"fields": "status_code"})]


def test_carousel_test_slide_is_served_as_public_png(env: dict[str, str]) -> None:
    response = make_client(env).get("/carousel-test/slide-1.png")
    assert response.status_code == 200
    assert response.headers["content-type"] == "image/png"
    assert response.content[:8] == bytes([0x89, 0x50, 0x4E, 0x47, 0x0D, 0x0A, 0x1A, 0x0A])


def test_delete_published_media_calls_meta_for_exact_media_id(env: dict[str, str]) -> None:
    graph = RecordingGraph()

    with authenticated_client(env, graph) as client:
        response = client.delete(
            "/api/v1/media/18492112315119502",
            headers={"X-Bridge-API-Key": env["BRIDGE_API_KEY"]},
        )

    assert response.status_code == 200
    assert response.json() == {"success": True}
    assert graph.deletes == ["18492112315119502"]
