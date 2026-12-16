from __future__ import annotations

import sqlite3

from instagram_bridge.crypto import TokenCipher
from instagram_bridge.storage import SQLiteStore


def test_token_is_encrypted_at_rest(env: dict[str, str]) -> None:
    store = SQLiteStore(env["DATABASE_PATH"], TokenCipher(env["TOKEN_ENCRYPTION_KEY"]))
    store.initialize()
    store.save_token("instagram", "ig-user", "plain-access-token", "bearer", None, ["instagram_business_basic"])

    with sqlite3.connect(env["DATABASE_PATH"]) as conn:
        stored = conn.execute("SELECT access_token_enc FROM oauth_tokens").fetchone()[0]

    assert "plain-access-token" not in stored
    assert store.get_token("instagram").access_token == "plain-access-token"


def test_webhook_ingest_is_persisted(env: dict[str, str]) -> None:
    store = SQLiteStore(env["DATABASE_PATH"], TokenCipher(env["TOKEN_ENCRYPTION_KEY"]))
    store.initialize()
    event_id = store.save_webhook_event("instagram", '{"entry":[]}')
    assert event_id > 0
    assert store.count_webhook_events() == 1
