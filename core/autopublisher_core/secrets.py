"""Secret access abstraction. Keys are never written to the DB, repo, APK or EXE.

Stage 2 provides environment-variable and in-memory stores. Persistent secure
storage (Windows Credential Manager / Android Keystore) arrives with the UIs.
"""
from __future__ import annotations

import os
from typing import Protocol


class SecretStore(Protocol):
    def get(self, name: str) -> str | None: ...


class EnvSecretStore:
    def __init__(self, prefix: str = ""):
        self.prefix = prefix

    def get(self, name: str) -> str | None:
        v = os.environ.get(self.prefix + name)
        return v.strip() if v and v.strip() else None


class MemorySecretStore:
    def __init__(self, values: dict[str, str] | None = None):
        self._v = dict(values or {})

    def set(self, name: str, value: str) -> None:
        self._v[name] = value

    def get(self, name: str) -> str | None:
        return self._v.get(name) or None

    def __repr__(self):  # never leak values in logs
        return f"MemorySecretStore(names={sorted(self._v)})"
