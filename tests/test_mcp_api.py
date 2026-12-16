from __future__ import annotations

import httpx
import pytest

from instagram_bridge.mcp_server import BridgeClient


@pytest.mark.asyncio
async def test_mcp_bridge_client_authenticates_with_api_key() -> None:
    def handler(request: httpx.Request) -> httpx.Response:
        assert request.headers["x-bridge-api-key"] == "bridge-key"
        return httpx.Response(200, json={"connected": True})

    async with httpx.AsyncClient(transport=httpx.MockTransport(handler)) as http:
        result = await BridgeClient("http://bridge:8000", "bridge-key", http).get("/api/v1/status")
    assert result == {"connected": True}
