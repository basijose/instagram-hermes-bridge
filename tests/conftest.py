from __future__ import annotations

import os
from pathlib import Path

import pytest
from cryptography.fernet import Fernet


@pytest.fixture
def env(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> dict[str, str]:
    values = {
        "META_APP_ID": "1502457792070522",
        "META_APP_SECRET": "test-app-secret",
        "META_BUSINESS_ID": "1207641854921177",
        "META_CONFIG_ID": "1193132439940665",
        "META_REDIRECT_URI": "https://waapi.coprica.com/instagram/tecnohilet/oauth/callback",
        "META_WEBHOOK_URL": "https://waapi.coprica.com/instagram/tecnohilet/webhook",
        "META_WEBHOOK_VERIFY_TOKEN": "test-verify-token",
        "BRIDGE_API_KEY": "test-api-key",
        "TOKEN_ENCRYPTION_KEY": Fernet.generate_key().decode(),
        "CSRF_SECRET": "test-csrf-secret-at-least-32-characters",
        "DATABASE_PATH": str(tmp_path / "bridge.db"),
        "GRAPH_API_VERSION": "v27.0",
        "PUBLIC_BASE_URL": "https://waapi.coprica.com",
    }
    for key, value in values.items():
        monkeypatch.setenv(key, value)
    return values
