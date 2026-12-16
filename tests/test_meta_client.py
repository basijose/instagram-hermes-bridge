from __future__ import annotations

import httpx
import pytest

from instagram_bridge.meta import MetaGraphClient, MetaGraphError


@pytest.mark.asyncio
async def test_graph_client_sends_token_as_authorization_header() -> None:
    seen: dict[str, str] = {}

    def handler(request: httpx.Request) -> httpx.Response:
        seen["authorization"] = request.headers.get("authorization", "")
        return httpx.Response(200, json={"id": "1", "username": "tecnohilet"})

    async with httpx.AsyncClient(transport=httpx.MockTransport(handler)) as http:
        client = MetaGraphClient(http, "v27.0")
        result = await client.get("me", "secret-token", {"fields": "id,username"})
    assert result["username"] == "tecnohilet"
    assert seen["authorization"] == "Bearer secret-token"


@pytest.mark.asyncio
async def test_graph_client_maps_meta_error_without_leaking_token() -> None:
    def handler(request: httpx.Request) -> httpx.Response:
        return httpx.Response(400, json={"error": {"message": "Bad token", "type": "OAuthException", "code": 190}})

    async with httpx.AsyncClient(transport=httpx.MockTransport(handler)) as http:
        client = MetaGraphClient(http, "v27.0")
        with pytest.raises(MetaGraphError) as exc:
            await client.get("me", "secret-token")
    assert exc.value.code == 190
    assert "secret-token" not in str(exc.value)
