"""Ollama provider: local on Windows, or a Windows PC on the LAN used from the phone."""
from __future__ import annotations

import base64

from .base import AIProvider, Availability, GenerationOutput
from .errors import ConfigError, ContentRejected, NetworkError, ProviderError, TemporaryError
from .http import request_json

DEFAULT_HOST = "http://127.0.0.1:11434"


class OllamaProvider(AIProvider):
    kind = "local"

    def __init__(self, model: str, host: str = DEFAULT_HOST, timeout: float = 300, name: str = "ollama"):
        self.model = model
        self.host = host.rstrip("/")
        self.timeout = timeout
        self.name = name

    def is_available(self) -> Availability:
        if not self.model:
            return Availability(False, "نام مدل Ollama تنظیم نشده است.")
        try:
            r = request_json("GET", f"{self.host}/api/tags", timeout=5)
        except NetworkError:
            return Availability(False, "Ollama در دسترس نیست (اجرا نشده یا آدرس اشتباه است).")
        if r.status != 200:
            return Availability(False, f"پاسخ نامعتبر از Ollama (HTTP {r.status}).")
        names = [m.get("name", "") for m in (r.json() or {}).get("models", [])]
        if self.model in names or (":" not in self.model and f"{self.model}:latest" in names):
            return Availability(True)
        return Availability(False, f"مدل «{self.model}» نصب نیست؛ با دستور «ollama pull {self.model}» نصبش کنید.")

    def supports_vision(self) -> bool | None:
        """True/False if Ollama reports capabilities, None if unknown (older Ollama)."""
        try:
            r = request_json("POST", f"{self.host}/api/show", {"model": self.model}, timeout=10)
        except NetworkError:
            return None
        caps = (r.json() or {}).get("capabilities") if r.status == 200 else None
        return None if caps is None else ("vision" in caps)

    def generate(self, prompt: str, images: list[bytes], system: str | None = None) -> GenerationOutput:
        msgs = []
        if system:
            msgs.append({"role": "system", "content": system})
        msgs.append({"role": "user", "content": prompt,
                     "images": [base64.b64encode(b).decode() for b in images]})
        body = {"model": self.model, "messages": msgs, "stream": False, "format": "json",
                "options": {"temperature": 0.9}}
        r = request_json("POST", f"{self.host}/api/chat", body, timeout=self.timeout)
        if r.status == 404:
            raise ConfigError(r.text[:300], f"مدل «{self.model}» روی Ollama نصب نیست.")
        if r.status >= 500:
            raise TemporaryError(f"HTTP {r.status}: {r.text[:300]}")
        if r.status != 200:
            raise ContentRejected(f"HTTP {r.status}: {r.text[:300]}")
        content = ((r.json() or {}).get("message") or {}).get("content", "")
        if not content.strip():
            raise TemporaryError("empty content")
        return GenerationOutput(content, self.model)
