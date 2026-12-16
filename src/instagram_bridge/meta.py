from __future__ import annotations

from typing import Any

import httpx


class MetaGraphError(RuntimeError):
    def __init__(self, status: int, code: int | None, message: str, type_: str | None = None) -> None:
        self.status = status
        self.code = code
        self.type = type_
        super().__init__(f"Meta Graph error {status}/{code}: {message}")


class MetaGraphClient:
    """Thin async client for Meta Graph API. Never logs tokens."""

    def __init__(self, http: httpx.AsyncClient, api_version: str, base_url: str = "https://graph.facebook.com") -> None:
        self._http = http
        self._base = f"{base_url.rstrip('/')}/{api_version}"

    def _headers(self, access_token: str) -> dict[str, str]:
        return {"Authorization": f"Bearer {access_token}", "Accept": "application/json"}

    async def _request(self, method: str, path: str, access_token: str, **kwargs: Any) -> Any:
        url = f"{self._base}/{path.lstrip('/')}"
        try:
            resp = await self._http.request(method, url, headers=self._headers(access_token), **kwargs)
        except httpx.HTTPError as exc:
            raise MetaGraphError(0, None, f"transport error: {type(exc).__name__}") from None
        if resp.status_code >= 400:
            try:
                err = resp.json().get("error", {})
            except ValueError:
                err = {}
            raise MetaGraphError(resp.status_code, err.get("code"), err.get("message", "unknown"), err.get("type"))
        return resp.json()

    async def get(self, path: str, access_token: str, params: dict[str, Any] | None = None) -> Any:
        return await self._request("GET", path, access_token, params=params)

    async def post(self, path: str, access_token: str, data: dict[str, Any] | None = None) -> Any:
        return await self._request("POST", path, access_token, data=data)

    async def delete(self, path: str, access_token: str) -> Any:
        return await self._request("DELETE", path, access_token)

    # ---- OAuth token exchange (uses app_secret, not a user token) ----
    async def exchange_code_for_token(
        self, code: str, app_id: str, app_secret: str, redirect_uri: str
    ) -> dict[str, Any]:
        url = f"{self._base}/oauth/access_token"
        try:
            resp = await self._http.get(
                url,
                params={
                    "client_id": app_id,
                    "client_secret": app_secret,
                    "redirect_uri": redirect_uri,
                    "code": code,
                },
            )
        except httpx.HTTPError as exc:
            raise MetaGraphError(0, None, f"transport error: {type(exc).__name__}") from None
        if resp.status_code >= 400:
            try:
                err = resp.json().get("error", {})
            except ValueError:
                err = {}
            raise MetaGraphError(resp.status_code, err.get("code"), err.get("message", "unknown"), err.get("type"))
        return resp.json()
