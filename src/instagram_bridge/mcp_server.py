from __future__ import annotations

import asyncio
import json
import logging
import os
from typing import Any

import httpx


logger = logging.getLogger("instagram_bridge.mcp")


class BridgeClient:
    """Thin HTTP client that calls the local bridge using an API key."""

    def __init__(self, base_url: str, api_key: str, client: httpx.AsyncClient | None = None) -> None:
        self._base = base_url.rstrip("/")
        self._key = api_key
        self._client = client
        self._owns_client = client is None

    async def _http(self) -> httpx.AsyncClient:
        if self._client is None:
            self._client = httpx.AsyncClient(timeout=httpx.Timeout(60.0, connect=10.0))
        return self._client

    def _headers(self) -> dict[str, str]:
        return {"X-Bridge-API-Key": self._key, "Accept": "application/json"}

    async def get(self, path: str, params: dict[str, Any] | None = None) -> Any:
        http = await self._http()
        resp = await http.get(f"{self._base}{path}", params=params, headers=self._headers())
        resp.raise_for_status()
        return resp.json()

    async def post(self, path: str, json_body: dict[str, Any] | None = None) -> Any:
        http = await self._http()
        resp = await http.post(f"{self._base}{path}", json=json_body, headers=self._headers())
        resp.raise_for_status()
        return resp.json()

    async def delete(self, path: str) -> Any:
        http = await self._http()
        resp = await http.delete(f"{self._base}{path}", headers=self._headers())
        resp.raise_for_status()
        return resp.json() if resp.content else {"ok": True}

    async def close(self) -> None:
        if self._owns_client and self._client is not None:
            await self._client.aclose()


def _build_server(client: BridgeClient):  # type: ignore[no-untyped-def]
    """Build the MCP server lazily so this module imports without the SDK."""
    from mcp.server.fastmcp import FastMCP

    mcp = FastMCP("instagram-hermes-bridge")

    @mcp.tool(description="Return bridge connection status and current token scopes.")
    async def ig_status() -> str:
        return json.dumps(await client.get("/api/v1/status"))

    @mcp.tool(description="Return the connected Instagram account profile.")
    async def ig_account() -> str:
        return json.dumps(await client.get("/api/v1/account"))

    @mcp.tool(description="List recent media. limit=1..100.")
    async def ig_list_media(limit: int = 25) -> str:
        return json.dumps(await client.get("/api/v1/media", {"limit": limit}))

    @mcp.tool(description="Get a single media object by id.")
    async def ig_get_media(media_id: str) -> str:
        return json.dumps(await client.get(f"/api/v1/media/{media_id}"))

    @mcp.tool(description="Get insights for a media id. metrics: comma separated.")
    async def ig_media_insights(media_id: str, metrics: str = "impressions,reach,engagement,saved") -> str:
        return json.dumps(await client.get(f"/api/v1/media/{media_id}/insights", {"metrics": metrics}))

    @mcp.tool(description="Get account-level insights.")
    async def ig_account_insights(metrics: str = "impressions,reach,profile_views", period: str = "day") -> str:
        return json.dumps(await client.get("/api/v1/account/insights", {"metrics": metrics, "period": period}))

    @mcp.tool(description="List comments and threaded replies on a media.")
    async def ig_list_comments(media_id: str) -> str:
        return json.dumps(await client.get(f"/api/v1/media/{media_id}/comments"))

    @mcp.tool(description="Reply to a comment by id.")
    async def ig_reply_comment(comment_id: str, message: str) -> str:
        return json.dumps(await client.post(f"/api/v1/comments/{comment_id}/reply", {"message": message}))

    @mcp.tool(description="Delete a comment by id.")
    async def ig_delete_comment(comment_id: str) -> str:
        return json.dumps(await client.delete(f"/api/v1/comments/{comment_id}"))

    @mcp.tool(description="Publish media. media_url MUST be public https. media_type: IMAGE|VIDEO|REELS.")
    async def ig_publish_media(
        media_url: str,
        media_type: str = "IMAGE",
        caption: str | None = None,
        thumb_offset: int | None = None,
    ) -> str:
        body: dict[str, Any] = {"media_url": media_url, "media_type": media_type}
        if caption is not None:
            body["caption"] = caption
        if thumb_offset is not None:
            body["thumb_offset"] = thumb_offset
        return json.dumps(await client.post("/api/v1/media/publish", body))

    @mcp.tool(description="Return recent stored webhook events.")
    async def ig_recent_webhooks(limit: int = 20) -> str:
        return json.dumps(await client.get("/api/v1/webhooks/recent", {"limit": limit}))

    return mcp


def main() -> None:
    base_url = os.environ.get("BRIDGE_BASE_URL", "http://127.0.0.1:8000")
    api_key = os.environ.get("BRIDGE_API_KEY")
    if not api_key:
        raise SystemExit("BRIDGE_API_KEY is required for the MCP server")
    client = BridgeClient(base_url, api_key)
    try:
        mcp = _build_server(client)
        mcp.run()
    finally:
        try:
            asyncio.run(client.close())
        except RuntimeError:
            pass


if __name__ == "__main__":
    main()
