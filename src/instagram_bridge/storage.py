from __future__ import annotations

import json
import sqlite3
import time
from dataclasses import dataclass
from pathlib import Path
from typing import Iterable

from .crypto import TokenCipher


SCHEMA = """
CREATE TABLE IF NOT EXISTS oauth_tokens (
    provider        TEXT PRIMARY KEY,
    account_id      TEXT NOT NULL,
    access_token_enc TEXT NOT NULL,
    token_type      TEXT NOT NULL,
    expires_at      INTEGER,
    scopes          TEXT NOT NULL,
    updated_at      INTEGER NOT NULL
);

CREATE TABLE IF NOT EXISTS webhook_events (
    id          INTEGER PRIMARY KEY AUTOINCREMENT,
    provider    TEXT NOT NULL,
    received_at INTEGER NOT NULL,
    payload     TEXT NOT NULL
);

CREATE TABLE IF NOT EXISTS oauth_state (
    state       TEXT PRIMARY KEY,
    created_at  INTEGER NOT NULL
);
"""


@dataclass(slots=True)
class StoredToken:
    provider: str
    account_id: str
    access_token: str
    token_type: str
    expires_at: int | None
    scopes: list[str]


class SQLiteStore:
    def __init__(self, path: str | Path, cipher: TokenCipher) -> None:
        self.path = str(path)
        self.cipher = cipher

    def _connect(self) -> sqlite3.Connection:
        Path(self.path).parent.mkdir(parents=True, exist_ok=True)
        conn = sqlite3.connect(self.path, isolation_level=None)
        conn.execute("PRAGMA journal_mode=WAL")
        conn.execute("PRAGMA foreign_keys=ON")
        return conn

    def initialize(self) -> None:
        with self._connect() as conn:
            conn.executescript(SCHEMA)

    # ---- OAuth tokens ----
    def save_token(
        self,
        provider: str,
        account_id: str,
        access_token: str,
        token_type: str,
        expires_at: int | None,
        scopes: Iterable[str],
    ) -> None:
        enc = self.cipher.encrypt(access_token)
        with self._connect() as conn:
            conn.execute(
                "INSERT INTO oauth_tokens(provider, account_id, access_token_enc, token_type, expires_at, scopes, updated_at)"
                " VALUES (?,?,?,?,?,?,?)"
                " ON CONFLICT(provider) DO UPDATE SET"
                " account_id=excluded.account_id, access_token_enc=excluded.access_token_enc,"
                " token_type=excluded.token_type, expires_at=excluded.expires_at,"
                " scopes=excluded.scopes, updated_at=excluded.updated_at",
                (provider, account_id, enc, token_type, expires_at, ",".join(scopes), int(time.time())),
            )

    def get_token(self, provider: str) -> StoredToken | None:
        with self._connect() as conn:
            row = conn.execute(
                "SELECT provider, account_id, access_token_enc, token_type, expires_at, scopes"
                " FROM oauth_tokens WHERE provider=?",
                (provider,),
            ).fetchone()
        if row is None:
            return None
        return StoredToken(
            provider=row[0],
            account_id=row[1],
            access_token=self.cipher.decrypt(row[2]),
            token_type=row[3],
            expires_at=row[4],
            scopes=[s for s in (row[5] or "").split(",") if s],
        )

    def delete_token(self, provider: str) -> None:
        with self._connect() as conn:
            conn.execute("DELETE FROM oauth_tokens WHERE provider=?", (provider,))

    # ---- Webhook events ----
    def save_webhook_event(self, provider: str, payload: str) -> int:
        with self._connect() as conn:
            cur = conn.execute(
                "INSERT INTO webhook_events(provider, received_at, payload) VALUES(?,?,?)",
                (provider, int(time.time()), payload),
            )
            return int(cur.lastrowid or 0)

    def count_webhook_events(self) -> int:
        with self._connect() as conn:
            return int(conn.execute("SELECT COUNT(*) FROM webhook_events").fetchone()[0])

    def recent_webhook_events(self, limit: int = 20) -> list[dict]:
        with self._connect() as conn:
            rows = conn.execute(
                "SELECT id, provider, received_at, payload FROM webhook_events ORDER BY id DESC LIMIT ?",
                (int(limit),),
            ).fetchall()
        return [
            {"id": r[0], "provider": r[1], "received_at": r[2], "payload": json.loads(r[3])}
            for r in rows
        ]
