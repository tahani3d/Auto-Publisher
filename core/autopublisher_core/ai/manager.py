"""Provider selection with persistent quota/cooldown state.

Priority = order of the `providers` list (online free first, then local, then wait).
A blocked provider is NEVER contacted again before its unblock time, so an
exhausted free quota can never trigger repeated requests.
"""
from __future__ import annotations

import time
from dataclasses import dataclass

from ..database import Database, utc_now
from .base import AIProvider
from .errors import (AuthError, ConfigError, ContentRejected, NetworkError,
                     NoProviderAvailable, QuotaExceeded, TemporaryError)

NETWORK_COOLDOWN = 30
TEMP_COOLDOWN = 60
DEFAULT_QUOTA_WAIT = 60
RECHECK_AFTER = 120


@dataclass
class GenerationResult:
    text: str
    provider: str
    model: str


@dataclass
class ProviderState:
    name: str
    blocked_until: float | None
    reason: str
    permanent: bool


class ProviderManager:
    def __init__(self, db: Database, providers: list[AIProvider], clock=time.time):
        names = [p.name for p in providers]
        if len(set(names)) != len(names):
            raise ValueError("provider names must be unique")
        self.db = db
        self.providers = providers
        self.clock = clock

    # -- state ------------------------------------------------------------
    def state(self, name: str) -> ProviderState | None:
        r = self.db.query_one("SELECT * FROM ai_providers WHERE name=?", (name,))
        if not r:
            return None
        return ProviderState(r["name"], r["blocked_until"], r["block_reason"] or "", bool(r["permanent"]))

    def _block(self, name: str, until: float | None, reason: str, permanent: bool = False) -> None:
        self.db.execute(
            "INSERT INTO ai_providers(name, blocked_until, block_reason, permanent, updated_at) "
            "VALUES (?,?,?,?,?) ON CONFLICT(name) DO UPDATE SET blocked_until=excluded.blocked_until, "
            "block_reason=excluded.block_reason, permanent=excluded.permanent, updated_at=excluded.updated_at",
            (name, until, reason, int(permanent), self.clock()))

    def reset_provider(self, name: str) -> None:
        """Clear a block (e.g. after the user fixed the API key)."""
        self.db.execute("DELETE FROM ai_providers WHERE name=?", (name,))

    def _blocked(self, name: str, now: float):
        st = self.state(name)
        if not st:
            return None
        if st.permanent:
            return (None, st.reason)
        if st.blocked_until and st.blocked_until > now:
            return (st.blocked_until, st.reason)
        return None

    def _local_limit(self, p: AIProvider, now: float):
        """Returns unblock time if a local pacing limit is hit, else None."""
        if p.rpm_limit:
            rows = self.db.query("SELECT ts FROM ai_usage WHERE provider=? AND ts>? ORDER BY ts",
                                 (p.name, now - 60))
            if len(rows) >= p.rpm_limit:
                return rows[len(rows) - p.rpm_limit]["ts"] + 60 + 0.5
        if p.rpd_limit:
            n = self.db.query_one("SELECT COUNT(*) c FROM ai_usage WHERE provider=? AND ts>=?",
                                  (p.name, p.day_start(now)))["c"]
            if n >= p.rpd_limit:
                return p.next_day_start(now)
        return None

    def usage_today(self, name: str) -> int:
        p = next(x for x in self.providers if x.name == name)
        return self.db.query_one("SELECT COUNT(*) c FROM ai_usage WHERE provider=? AND ts>=?",
                                 (name, p.day_start(self.clock())))["c"]

    def _log(self, content_id, provider, success: bool, message: str) -> None:
        self.db.execute(
            "INSERT INTO generation_log(created_at, content_id, provider, success, message) VALUES (?,?,?,?,?)",
            (utc_now(), content_id, provider, int(success), message[:500]))

    # -- main entry -------------------------------------------------------
    def generate(self, prompt: str, images: list[bytes], system: str | None = None,
                 content_id: str | None = None) -> GenerationResult:
        now = self.clock()
        reasons: dict[str, str] = {}
        retry_times: list[float] = []
        rejected: ContentRejected | None = None

        for p in self.providers:
            blk = self._blocked(p.name, now)
            if blk:
                until, why = blk
                reasons[p.name] = why or "مسدود موقت"
                if until:
                    retry_times.append(until)
                continue
            avail = p.is_available()
            if not avail.ok:
                reasons[p.name] = avail.reason
                continue
            wait = self._local_limit(p, now)
            if wait:
                reasons[p.name] = "سقف محلی تعداد درخواست رسیده است."
                retry_times.append(wait)
                continue

            cur = self.db.execute("INSERT INTO ai_usage(provider, ts) VALUES (?,?)", (p.name, now))
            usage_id = cur.lastrowid
            try:
                out = p.generate(prompt, images, system)
            except QuotaExceeded as e:
                if e.daily:
                    until = p.next_day_start(now)
                elif e.retry_after is not None:
                    until = now + e.retry_after + 1
                else:
                    until = now + DEFAULT_QUOTA_WAIT
                self._block(p.name, until, "سهمیه تمام شده")
                retry_times.append(until)
                reasons[p.name] = e.user_message
                self._log(content_id, p.name, False, f"quota: {e.technical}")
            except NetworkError as e:
                self.db.execute("DELETE FROM ai_usage WHERE id=?", (usage_id,))
                until = now + NETWORK_COOLDOWN
                self._block(p.name, until, "اتصال برقرار نیست")
                retry_times.append(until)
                reasons[p.name] = e.user_message
                self._log(content_id, p.name, False, f"network: {e.technical}")
            except TemporaryError as e:
                until = now + TEMP_COOLDOWN
                self._block(p.name, until, "خطای موقت سرویس")
                retry_times.append(until)
                reasons[p.name] = e.user_message
                self._log(content_id, p.name, False, f"temporary: {e.technical}")
            except (AuthError, ConfigError) as e:
                self._block(p.name, None, e.user_message, permanent=True)
                reasons[p.name] = e.user_message
                self._log(content_id, p.name, False, f"config: {e.technical}")
            except ContentRejected as e:
                rejected = e
                reasons[p.name] = e.user_message
                self._log(content_id, p.name, False, f"rejected: {e.technical}")
            else:
                self._log(content_id, p.name, True, "ok")
                return GenerationResult(out.text, p.name, out.model)

        if rejected and not retry_times:
            raise rejected
        retry_at = min(retry_times) if retry_times else now + RECHECK_AFTER
        raise NoProviderAvailable(
            "هیچ سرویس هوش مصنوعی رایگانی فعلاً در دسترس نیست؛ تولید کپشن در صف انتظار می‌ماند.",
            "; ".join(f"{k}: {v}" for k, v in reasons.items()), retry_at=retry_at, reasons=reasons)
