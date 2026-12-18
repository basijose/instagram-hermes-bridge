from __future__ import annotations

import asyncio
import json
import logging
import secrets
import time
from contextlib import asynccontextmanager
from pathlib import Path
from typing import Any, Literal
from urllib.parse import urlencode

import httpx
from fastapi import Depends, FastAPI, Header, HTTPException, Query, Request, Response
from fastapi.responses import JSONResponse, PlainTextResponse, RedirectResponse
from fastapi.staticfiles import StaticFiles
from pydantic import BaseModel, Field, field_validator
from itsdangerous import BadSignature, SignatureExpired, URLSafeTimedSerializer

from .config import Settings, get_settings
from .crypto import TokenCipher
from .meta import MetaGraphClient, MetaGraphError
from .security import MediaUrlError, validate_public_https_url, verify_webhook_signature
from .storage import SQLiteStore

logger = logging.getLogger("instagram_bridge")

OAUTH_AUTHORIZE_URL = "https://www.facebook.com/{v}/dialog/oauth"
GRAPH_BASE = "https://graph.facebook.com"
STATE_COOKIE = "ig_oauth_state"
STATE_TTL_SECONDS = 600
MEDIA_PUBLISH_POLL_INTERVAL = 2.0
MEDIA_PUBLISH_MAX_POLLS = 30


# ---------- Request models ----------

class PublishMediaRequest(BaseModel):
    media_url: str
    media_type: Literal["IMAGE", "VIDEO", "REELS"] = "IMAGE"
    caption: str | None = Field(default=None, max_length=2200)
    thumb_offset: int | None = None

    @field_validator("media_url")
    @classmethod
    def _validate_url(cls, v: str) -> str:
        try:
            return validate_public_https_url(v)
        except MediaUrlError as exc:
            raise ValueError(str(exc)) from exc


class PrepareCarouselRequest(BaseModel):
    image_urls: list[str] = Field(min_length=2, max_length=10)
    caption: str | None = Field(default=None, max_length=2200)

    @field_validator("image_urls")
    @classmethod
    def _validate_image_urls(cls, image_urls: list[str]) -> list[str]:
        try:
            return [validate_public_https_url(image_url) for image_url in image_urls]
        except MediaUrlError as exc:
            raise ValueError(str(exc)) from exc


class CommentReplyRequest(BaseModel):
    message: str = Field(min_length=1, max_length=2200)


# ---------- App factory ----------

def create_app(settings: Settings | None = None) -> FastAPI:
    settings = settings or get_settings()
    settings.ensure_data_dir()

    cipher = TokenCipher(settings.token_encryption_key)
    store = SQLiteStore(settings.database_path, cipher)
    store.initialize()
    state_signer = URLSafeTimedSerializer(settings.csrf_secret, salt="instagram-oauth-state-v1")

    @asynccontextmanager
    async def lifespan(app: FastAPI):  # type: ignore[no-untyped-def]
        timeout = httpx.Timeout(30.0, connect=10.0)
        app.state.http = httpx.AsyncClient(timeout=timeout)
        app.state.graph = MetaGraphClient(app.state.http, settings.graph_api_version)
        app.state.store = store
        app.state.settings = settings
        try:
            yield
        finally:
            await app.state.http.aclose()

    app = FastAPI(title="Instagram Hermes Bridge", version="1.0.0", lifespan=lifespan)
    carousel_test_dir = Path(__file__).resolve().parent / "static" / "carousel-test"
    app.mount("/carousel-test", StaticFiles(directory=carousel_test_dir), name="carousel-test")

    # ---------- Dependencies ----------
    def require_api_key(x_bridge_api_key: str | None = Header(default=None)) -> None:
        if not x_bridge_api_key or not secrets.compare_digest(x_bridge_api_key, settings.bridge_api_key):
            raise HTTPException(status_code=401, detail="Invalid or missing X-Bridge-API-Key")

    async def require_token() -> Any:
        tok = store.get_token("instagram")
        if tok is None:
            raise HTTPException(status_code=409, detail="Not connected. Start OAuth at /instagram/tecnohilet/oauth/start")
        return tok

    # ---------- Health ----------
    @app.get("/health")
    async def health() -> dict[str, Any]:
        return {"ok": True, "graph_api_version": settings.graph_api_version}

    # ---------- OAuth ----------
    @app.get("/instagram/tecnohilet/oauth/start")
    async def oauth_start() -> Response:
        state = state_signer.dumps({"nonce": secrets.token_urlsafe(32)})
        # Unified Login permissions are controlled by config_id. Sending the
        # Instagram permission names as Facebook OAuth scopes makes Meta reject
        # the request as "Invalid Scopes".
        params = {
            "client_id": settings.meta_app_id,
            "redirect_uri": settings.meta_redirect_uri,
            "state": state,
            "response_type": "code",
            "config_id": settings.meta_config_id,
        }
        url = OAUTH_AUTHORIZE_URL.format(v=settings.graph_api_version) + "?" + urlencode(params)
        resp = RedirectResponse(url, status_code=307)
        resp.set_cookie(
            STATE_COOKIE, state, max_age=STATE_TTL_SECONDS, httponly=True, secure=True, samesite="lax"
        )
        return resp

    @app.get("/instagram/tecnohilet/oauth/callback")
    async def oauth_callback(
        request: Request,
        code: str | None = Query(default=None),
        state: str | None = Query(default=None),
        error: str | None = Query(default=None),
        error_description: str | None = Query(default=None),
    ) -> Response:
        if error:
            raise HTTPException(status_code=400, detail=f"OAuth denied: {error}: {error_description or ''}")
        cookie_state = request.cookies.get(STATE_COOKIE)
        valid_state = False
        if state and cookie_state and secrets.compare_digest(state, cookie_state):
            try:
                state_signer.loads(state, max_age=STATE_TTL_SECONDS)
                valid_state = True
            except (BadSignature, SignatureExpired):
                valid_state = False
        if not code or not valid_state:
            raise HTTPException(status_code=400, detail="Invalid OAuth state")

        try:
            token = await app.state.graph.exchange_code_for_token(
                code=code,
                app_id=settings.meta_app_id,
                app_secret=settings.meta_app_secret,
                redirect_uri=settings.meta_redirect_uri,
            )
        except MetaGraphError as exc:
            raise HTTPException(status_code=502, detail=f"Token exchange failed: {exc}") from None

        access_token = token.get("access_token")
        if not access_token:
            raise HTTPException(status_code=502, detail="Token exchange returned no access_token")
        expires_in = token.get("expires_in")
        expires_at = int(time.time()) + int(expires_in) if expires_in else None

        # A Unified Login token represents the Business Integration System
        # User. Discover the Instagram assets explicitly instead of treating
        # /me as the Instagram account.
        try:
            integration_user = await app.state.graph.get(
                "me", access_token, {"fields": "client_business_id"}
            )
            assigned = await app.state.graph.get(
                "me/assigned_instagram_accounts",
                access_token,
                {"fields": "id,username"},
            )
        except MetaGraphError as exc:
            raise HTTPException(status_code=502, detail=f"Instagram account discovery failed: {exc}") from None

        accounts = assigned.get("data", []) if isinstance(assigned, dict) else []
        account = next(
            (item for item in accounts if str(item.get("username", "")).lower() == "tecnohilet"),
            accounts[0] if accounts else None,
        )
        if not account or not account.get("id"):
            raise HTTPException(
                status_code=502,
                detail="No Instagram professional account was shared during Unified Login",
            )

        store.save_token(
            "instagram",
            account_id=str(account["id"]),
            access_token=access_token,
            token_type=token.get("token_type", "bearer"),
            expires_at=expires_at,
            scopes=settings.scope_list,
        )
        resp = JSONResponse(
            {
                "connected": True,
                "account": account,
                "client_business_id": integration_user.get("client_business_id"),
            }
        )
        resp.delete_cookie(STATE_COOKIE)
        return resp

    # ---------- Status / account ----------
    @app.get("/api/v1/status", dependencies=[Depends(require_api_key)])
    async def status() -> dict[str, Any]:
        tok = store.get_token("instagram")
        if tok is None:
            return {"connected": False}
        return {
            "connected": True,
            "account_id": tok.account_id,
            "scopes": tok.scopes,
            "expires_at": tok.expires_at,
            "graph_api_version": settings.graph_api_version,
        }

    @app.get("/api/v1/account", dependencies=[Depends(require_api_key)])
    async def account(tok=Depends(require_token)) -> Any:
        return await app.state.graph.get(
            tok.account_id,
            tok.access_token,
            {"fields": "id,username,account_type,media_count,followers_count,follows_count,name,biography,profile_picture_url,website"},
        )

    # ---------- Profile / media reads ----------
    @app.get("/api/v1/media", dependencies=[Depends(require_api_key)])
    async def list_media(
        limit: int = Query(default=25, ge=1, le=100),
        tok=Depends(require_token),
    ) -> Any:
        return await app.state.graph.get(
            f"{tok.account_id}/media",
            tok.access_token,
            {
                "fields": "id,caption,media_type,media_url,permalink,thumbnail_url,timestamp,like_count,comments_count",
                "limit": limit,
            },
        )

    @app.get("/api/v1/media/{media_id}", dependencies=[Depends(require_api_key)])
    async def get_media(media_id: str, tok=Depends(require_token)) -> Any:
        return await app.state.graph.get(
            media_id,
            tok.access_token,
            {"fields": "id,caption,media_type,media_url,permalink,thumbnail_url,timestamp,like_count,comments_count,owner,children{media_url,media_type}"},
        )

    @app.delete("/api/v1/media/{media_id}", dependencies=[Depends(require_api_key)])
    async def delete_media(media_id: str, tok=Depends(require_token)) -> Any:
        return await app.state.graph.delete(media_id, tok.access_token)

    @app.get("/api/v1/media/{media_id}/insights", dependencies=[Depends(require_api_key)])
    async def media_insights(
        media_id: str,
        metrics: str = Query(default="impressions,reach,engagement,saved"),
        tok=Depends(require_token),
    ) -> Any:
        return await app.state.graph.get(
            f"{media_id}/insights",
            tok.access_token,
            {"metric": metrics},
        )

    @app.get("/api/v1/account/insights", dependencies=[Depends(require_api_key)])
    async def account_insights(
        metrics: str = Query(default="impressions,reach,profile_views"),
        period: str = Query(default="day"),
        tok=Depends(require_token),
    ) -> Any:
        return await app.state.graph.get(
            f"{tok.account_id}/insights",
            tok.access_token,
            {"metric": metrics, "period": period},
        )

    # ---------- Comments ----------
    @app.get("/api/v1/media/{media_id}/comments", dependencies=[Depends(require_api_key)])
    async def list_comments(media_id: str, tok=Depends(require_token)) -> Any:
        return await app.state.graph.get(
            f"{media_id}/comments",
            tok.access_token,
            {"fields": "id,text,username,timestamp,like_count,replies{id,text,username,timestamp}"},
        )

    @app.post("/api/v1/comments/{comment_id}/reply", dependencies=[Depends(require_api_key)])
    async def reply_comment(comment_id: str, body: CommentReplyRequest, tok=Depends(require_token)) -> Any:
        return await app.state.graph.post(
            f"{comment_id}/replies",
            tok.access_token,
            {"message": body.message},
        )

    @app.delete("/api/v1/comments/{comment_id}", dependencies=[Depends(require_api_key)])
    async def delete_comment(comment_id: str, tok=Depends(require_token)) -> Any:
        return await app.state.graph.delete(comment_id, tok.access_token)

    # ---------- Prepared carousels ----------
    @app.get("/api/v1/containers/status", dependencies=[Depends(require_api_key)])
    async def container_status(
        container_id: str = Query(min_length=1),
        tok=Depends(require_token),
    ) -> Any:
        return await app.state.graph.get(container_id, tok.access_token, {"fields": "status_code"})

    @app.post("/api/v1/carousels/prepare", dependencies=[Depends(require_api_key)])
    async def prepare_carousel(body: PrepareCarouselRequest, tok=Depends(require_token)) -> dict[str, Any]:
        child_container_ids: list[str] = []
        for image_url in body.image_urls:
            child = await app.state.graph.post(
                f"{tok.account_id}/media",
                tok.access_token,
                {"image_url": image_url, "is_carousel_item": True},
            )
            child_container_id = child.get("id")
            if not child_container_id:
                raise HTTPException(status_code=502, detail="Meta did not return a child container id")
            child_container_ids.append(child_container_id)

        parent_params: dict[str, Any] = {
            "media_type": "CAROUSEL",
            "children": ",".join(child_container_ids),
        }
        if body.caption is not None:
            parent_params["caption"] = body.caption
        parent = await app.state.graph.post(f"{tok.account_id}/media", tok.access_token, parent_params)
        carousel_container_id = parent.get("id")
        if not carousel_container_id:
            raise HTTPException(status_code=502, detail="Meta did not return a carousel container id")

        return {
            "child_container_ids": child_container_ids,
            "carousel_container_id": carousel_container_id,
            "published": False,
        }

    # ---------- Media publishing ----------
    @app.post("/api/v1/media/publish", dependencies=[Depends(require_api_key)])
    async def publish_media(body: PublishMediaRequest) -> Any:
        # Body validation (especially public HTTPS media URL) runs before token lookup.
        tok = await require_token()
        # 1) Create container
        container_params: dict[str, Any] = {"caption": body.caption or ""}
        if body.media_type == "IMAGE":
            container_params["image_url"] = body.media_url
        else:
            container_params["media_type"] = body.media_type
            container_params["video_url"] = body.media_url
            if body.thumb_offset is not None:
                container_params["thumb_offset"] = body.thumb_offset
        container = await app.state.graph.post(f"{tok.account_id}/media", tok.access_token, container_params)
        creation_id = container.get("id")
        if not creation_id:
            raise HTTPException(status_code=502, detail="Meta did not return a container id")

        # 2) Poll status for videos/reels
        if body.media_type in {"VIDEO", "REELS"}:
            for _ in range(MEDIA_PUBLISH_MAX_POLLS):
                await asyncio.sleep(MEDIA_PUBLISH_POLL_INTERVAL)
                status_resp = await app.state.graph.get(
                    creation_id, tok.access_token, {"fields": "status_code"}
                )
                code = status_resp.get("status_code")
                if code == "FINISHED":
                    break
                if code == "ERROR":
                    raise HTTPException(status_code=502, detail="Meta reported media processing ERROR")
            else:
                raise HTTPException(status_code=504, detail="Media processing timed out")

        # 3) Publish
        published = await app.state.graph.post(
            f"{tok.account_id}/media_publish", tok.access_token, {"creation_id": creation_id}
        )
        return {"creation_id": creation_id, "published": published}

    # ---------- Webhook ----------
    @app.get("/instagram/tecnohilet/webhook")
    async def webhook_verify(
        hub_mode: str = Query(alias="hub.mode"),
        hub_verify_token: str = Query(alias="hub.verify_token"),
        hub_challenge: str = Query(alias="hub.challenge"),
    ) -> Response:
        if hub_mode != "subscribe" or not secrets.compare_digest(hub_verify_token, settings.meta_webhook_verify_token):
            raise HTTPException(status_code=403, detail="Invalid verify token")
        return PlainTextResponse(hub_challenge)

    @app.post("/instagram/tecnohilet/webhook")
    async def webhook_ingest(
        request: Request,
        x_hub_signature_256: str | None = Header(default=None, alias="X-Hub-Signature-256"),
    ) -> Response:
        body = await request.body()
        if not verify_webhook_signature(body, x_hub_signature_256, settings.meta_app_secret):
            raise HTTPException(status_code=401, detail="Invalid X-Hub-Signature-256")
        try:
            payload = body.decode("utf-8")
            json.loads(payload)  # validate JSON
        except (UnicodeDecodeError, json.JSONDecodeError):
            raise HTTPException(status_code=400, detail="Invalid JSON body") from None
        event_id = store.save_webhook_event("instagram", payload)
        logger.info("webhook event stored id=%s bytes=%s", event_id, len(body))
        return JSONResponse({"accepted": True, "event_id": event_id}, status_code=202)

    @app.get("/api/v1/webhooks/recent", dependencies=[Depends(require_api_key)])
    async def webhook_recent(limit: int = Query(default=20, ge=1, le=100)) -> Any:
        return {"events": store.recent_webhook_events(limit=limit)}

    return app


def run() -> None:
    """Entry point for `instagram-bridge` console script."""
    import uvicorn

    settings = get_settings()
    uvicorn.run(
        "instagram_bridge.app:create_app",
        factory=True,
        host="0.0.0.0",
        port=8000,
        log_level=settings.log_level.lower(),
    )
