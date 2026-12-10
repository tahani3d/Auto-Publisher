"""Key/value settings stored in SQLite. NEVER store API keys here."""
from __future__ import annotations

from .database import Database

_FORBIDDEN_HINTS = ("key", "token", "secret", "password")


class SettingsStore:
    def __init__(self, db: Database):
        self.db = db

    def get(self, key: str, default: str | None = None) -> str | None:
        row = self.db.query_one("SELECT value FROM settings WHERE key=?", (key,))
        return row["value"] if row else default

    def set(self, key: str, value: str) -> None:
        if any(h in key.lower() for h in _FORBIDDEN_HINTS):
            raise ValueError("secrets must not be stored in settings; use a SecretStore")
        self.db.execute(
            "INSERT INTO settings(key,value) VALUES (?,?) "
            "ON CONFLICT(key) DO UPDATE SET value=excluded.value", (key, value))

    def get_bool(self, key: str, default: bool = False) -> bool:
        v = self.get(key)
        return default if v is None else v == "1"

    def set_bool(self, key: str, value: bool) -> None:
        self.set(key, "1" if value else "0")
