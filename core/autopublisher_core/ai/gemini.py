"""Gemini (Google AI Studio) provider: standard generateContent calls only.

Zero-cost safeguards: only the standard endpoint is used (no priority/flex/paid options), a
429 is never retried here (the ProviderManager puts the provider on cooldown), and the key is
sent only in the x-goog-api-key header. The model name is configuration because models and
their free quotas change; verify() checks the model exists without spending generation quota.
Note: on the free tier Google may use submitted content to improve its products.
"""
from __future__ import annotations

import base64
import re
from datetime import datetime, timedelta, timezone
from typing import Callable

from .base import AIProvider, Availability, GenerationOutput
from .errors import (AuthError, ConfigError, ContentRejected, QuotaExceeded, ProviderError,
                     TemporaryError)
from .http import request_json

DEFAULT_BASE_URL = "https://generativelanguage.googleapis.com/v1beta"
DEFAULT_MODEL = "gemini-3.6-flash"  # configurable: confirm free quota for it in AI Studio
_BLOCK_REASONS = {"SAFETY", "PROHIBITED_CONTENT", "BLOCKLIST", "IMAGE_SAFETY", "RECITATION", "SPII"}


def _mime(data: bytes) -> str:
    if data[:8] == b"\x89PNG\r\n\x1a\n":
        return "image/png"
    if data[:4] == b"RIFF" and data[8:12] == b"WEBP":
        return "image/webp"
    return "image/jpeg"


def _pacific(now: float):
    try:
        from zoneinfo import ZoneInfo
        return ZoneInfo("America/Los_Angeles")
    except Exception:  # no tz database (e.g. Windows without tzdata): fixed UTC-8
        return timezone(timedelta(hours=-8))


class GeminiProvider(AIProvider):
    kind = "online"

    def __init__(self, key_getter: Callable[[], str | None], model: str = DEFAULT_MODEL,
                 base_url: str = DEFAULT_BASE_URL, timeout: float = 60, name: str = "gemini",
                 rpm_limit: int | None = None, rpd_limit: int | None = None):
        self._key = key_getter
        self.model = model
        self.base_url = base_url.rstrip("/")
        self.timeout = timeout
        self.name = name
        self.rpm_limit = rpm_limit
        self.rpd_limit = rpd_limit

    def is_available(self) -> Availability:
        if not self.model:
            return Availability(False, "نام مدل Gemini تنظیم نشده است.")
        if not self._key():
            return Availability(False, "کلید API رایگان Gemini تنظیم نشده است.")
        return Availability(True)

    def verify(self) -> Availability:
        """Check key+model with a models.get call (does not consume generation quota)."""
        a = self.is_available()
        if not a.ok:
            return a
        r = request_json("GET", f"{self.base_url}/models/{self.model}", headers=self._headers(),
                         timeout=self.timeout)
        if r.status == 200:
            return Availability(True)
        return Availability(False, self._map_error(r).user_message)

    def _headers(self):
        return {"x-goog-api-key": self._key() or ""}

    def generate(self, prompt: str, images: list[bytes], system: str | None = None) -> GenerationOutput:
        if not self._key():
            raise AuthError("no api key", "کلید API رایگان Gemini تنظیم نشده است.")
        parts = [{"inline_data": {"mime_type": _mime(b), "data": base64.b64encode(b).decode()}}
                 for b in images]
        parts.append({"text": prompt})
        body = {"contents": [{"role": "user", "parts": parts}],
                "generationConfig": {"temperature": 0.9, "responseMimeType": "application/json"}}
        if system:
            body["systemInstruction"] = {"parts": [{"text": system}]}
        r = request_json("POST", f"{self.base_url}/models/{self.model}:generateContent", body,
                         self._headers(), self.timeout)
        if r.status != 200:
            raise self._map_error(r)
        data = r.json() or {}
        reason = (data.get("promptFeedback") or {}).get("blockReason")
        if reason:
            raise ContentRejected(f"blockReason={reason}", "تصویر یا درخواست توسط فیلتر ایمنی سرویس رد شد.")
        cands = data.get("candidates") or []
        if not cands:
            raise TemporaryError("no candidates in response")
        cand = cands[0]
        text = "".join(p.get("text", "") for p in (cand.get("content") or {}).get("parts", [])
                       if not p.get("thought"))
        if not text.strip():
            fr = cand.get("finishReason", "")
            if fr in _BLOCK_REASONS:
                raise ContentRejected(f"finishReason={fr}", "تصویر توسط فیلتر ایمنی سرویس رد شد.")
            raise TemporaryError(f"empty answer, finishReason={fr}")
        return GenerationOutput(text, self.model)

    @staticmethod
    def _map_error(r) -> ProviderError:
        body = r.json() or {}
        err = body.get("error", {}) if isinstance(body, dict) else {}
        msg = str(err.get("message", r.text))[:400]
        low = msg.lower()
        tech = f"HTTP {r.status}: {msg}"
        if "location is not supported" in low:
            return ConfigError(tech, "این سرویس در منطقه/شبکه فعلی شما پشتیبانی نمی‌شود؛ از Ollama استفاده کنید.")
        if r.status == 429 or err.get("status") == "RESOURCE_EXHAUSTED":
            retry, daily = None, False
            for d in err.get("details") or []:
                m = re.fullmatch(r"\s*([\d.]+)s\s*", str(d.get("retryDelay", "")))
                if m:
                    retry = float(m.group(1))
                for v in d.get("violations") or []:
                    if "perday" in str(v.get("quotaId", "")).lower():
                        daily = True
            if r.headers.get("retry-after", "").replace(".", "", 1).isdigit():
                retry = float(r.headers["retry-after"])
            return QuotaExceeded(tech, retry_after=retry, daily=daily)
        if r.status in (401, 403) or "api key not valid" in low or "api_key_invalid" in low:
            return AuthError(tech, "کلید API نامعتبر است یا دسترسی ندارد.")
        if r.status == 404:
            return ConfigError(tech, "مدل یا آدرس سرویس پیدا نشد؛ نام مدل را بررسی کنید.")
        if r.status >= 500:
            return TemporaryError(tech)
        return ContentRejected(tech, "درخواست توسط سرویس پذیرفته نشد.")

    # Google resets free-tier daily quotas at midnight Pacific time
    def day_start(self, now: float) -> float:
        tz = _pacific(now)
        local = datetime.fromtimestamp(now, tz)
        return local.replace(hour=0, minute=0, second=0, microsecond=0).timestamp()

    def next_day_start(self, now: float) -> float:
        tz = _pacific(now)
        local = datetime.fromtimestamp(now, tz)
        nxt = (local + timedelta(days=1)).replace(hour=0, minute=0, second=0, microsecond=0)
        return nxt.timestamp()
