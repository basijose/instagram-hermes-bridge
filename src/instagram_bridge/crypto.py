from __future__ import annotations

from cryptography.fernet import Fernet, InvalidToken


class TokenCipher:
    """Symmetric Fernet encryption for OAuth tokens at rest."""

    def __init__(self, key: str) -> None:
        self._fernet = Fernet(key.encode() if isinstance(key, str) else key)

    def encrypt(self, plaintext: str) -> str:
        return self._fernet.encrypt(plaintext.encode("utf-8")).decode("ascii")

    def decrypt(self, ciphertext: str) -> str:
        try:
            return self._fernet.decrypt(ciphertext.encode("ascii")).decode("utf-8")
        except InvalidToken as exc:
            raise ValueError("Unable to decrypt stored token; check TOKEN_ENCRYPTION_KEY") from exc


def generate_key() -> str:
    """Convenience helper to generate a fresh Fernet key."""
    return Fernet.generate_key().decode("ascii")
