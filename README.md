# Instagram Hermes Bridge

Production-ready local bridge to the **Meta Graph API v27.0** for Instagram (Unified Login) plus a stdio **MCP server** that Hermes connects to with an API key. Targets Linux/Docker in production; developed on Windows.

DMs are **intentionally out of scope** — they live in the existing Z-PRO system. This project focuses on **profile, media read, insights, comments, media publishing, OAuth, and webhook ingest**.

## Features

- OAuth start/callback with CSRF state cookie, Meta **Unified Login** `config_id` support
- Encrypted token storage (Fernet) in SQLite on a persistent Docker volume
- API-key-protected JSON API: status, account, media list/get, media insights, account insights, comments list/reply/delete, media publish
- Media publish enforces **public HTTPS media URLs** (private/loopback/non-FQDN rejected before any Graph call)
- Webhook verification (`hub.challenge`) + ingest with **X-Hub-Signature-256** HMAC check
- stdio **MCP server** (`instagram-hermes-mcp`) that exposes every bridge operation as a tool
- Dockerfile + docker-compose with `/data` volume, non-root user, healthcheck
- Full test suite (pytest), no network required

## URLs (register these in the Meta App Dashboard)

- OAuth redirect: `https://waapi.coprica.com/instagram/tecnohilet/oauth/callback`
- Webhook: `https://waapi.coprica.com/instagram/tecnohilet/webhook`

## Install (local dev)

```bash
uv sync --extra test
cp .env.example .env   # then fill the __set_me__ values
uv run instagram-bridge
```

Generate secrets:
```bash
python -c "import secrets;print(secrets.token_urlsafe(48))"              # BRIDGE_API_KEY / CSRF_SECRET
python -c "from cryptography.fernet import Fernet;print(Fernet.generate_key().decode())"  # TOKEN_ENCRYPTION_KEY
python -c "import secrets;print(secrets.token_urlsafe(24))"              # META_WEBHOOK_VERIFY_TOKEN
```

## Run tests

```bash
uv run pytest
```

## Run in Docker

```bash
docker compose build
docker compose up -d
docker compose logs -f bridge
```

The `/data` volume persists `bridge.db` (encrypted tokens + webhook events).

## Hermes MCP wiring

Add to `~/.hermes/config.yaml`:

```yaml
mcp_servers:
  instagram:
    command: "instagram-hermes-mcp"
    env:
      BRIDGE_BASE_URL: "http://127.0.0.1:8000"
      BRIDGE_API_KEY: "<the same value as in .env>"
    timeout: 120
```

Tools appear as `mcp_instagram_ig_status`, `mcp_instagram_ig_publish_media`, etc.

## Security invariants

- **No secret is hard-coded** — all secrets come from the environment; `.env.example` contains placeholders only.
- OAuth callback requires a matching signed `ig_oauth_state` cookie (CSRF).
- Webhook POSTs without a valid `sha256=` HMAC are rejected with 401 before any parsing.
- Tokens are encrypted at rest with Fernet; the DB file contains only ciphertext.
- Media publish validates the `media_url` is `https://` + public FQDN before contacting Meta.
- Private/loopback hosts and non-HTTPS URLs are refused.

## API surface

| Method | Path | Auth |
|---|---|---|
| GET | `/health` | public |
| GET | `/instagram/tecnohilet/oauth/start` | public (sets state cookie) |
| GET | `/instagram/tecnohilet/oauth/callback` | state cookie |
| GET | `/instagram/tecnohilet/webhook` | `hub.verify_token` |
| POST | `/instagram/tecnohilet/webhook` | `X-Hub-Signature-256` |
| GET | `/api/v1/status` | `X-Bridge-API-Key` |
| GET | `/api/v1/account` | `X-Bridge-API-Key` |
| GET | `/api/v1/media` | `X-Bridge-API-Key` |
| GET | `/api/v1/media/{id}` | `X-Bridge-API-Key` |
| GET | `/api/v1/media/{id}/insights` | `X-Bridge-API-Key` |
| GET | `/api/v1/account/insights` | `X-Bridge-API-Key` |
| GET | `/api/v1/media/{id}/comments` | `X-Bridge-API-Key` |
| POST | `/api/v1/comments/{id}/reply` | `X-Bridge-API-Key` |
| DELETE | `/api/v1/comments/{id}` | `X-Bridge-API-Key` |
| POST | `/api/v1/media/publish` | `X-Bridge-API-Key` |
| GET | `/api/v1/webhooks/recent` | `X-Bridge-API-Key` |
