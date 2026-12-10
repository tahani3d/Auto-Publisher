"""Small command line tool to try the AI caption engine for real.

  GEMINI_API_KEY=... python -m autopublisher_core.cli caption --folder photos --db test.db
  python -m autopublisher_core.cli caption --folder photos --ollama-model gemma3:4b --no-gemini

The API key is read ONLY from the GEMINI_API_KEY environment variable.
"""
from __future__ import annotations

import argparse
import os
import sys
import time

from . import ContentRepository, Database, FolderScanner, SettingsStore
from .ai import GeminiProvider, OllamaProvider, ProviderManager
from .ai.gemini import DEFAULT_BASE_URL, DEFAULT_MODEL
from .ai.ollama import DEFAULT_HOST
from .captions import CaptionRepository, CaptionService
from .secrets import EnvSecretStore


def main(argv=None, env=None) -> int:
    for stream in (sys.stdout, sys.stderr):
        try:
            stream.reconfigure(encoding="utf-8")
        except Exception:
            pass
    ap = argparse.ArgumentParser(prog="autopublisher_core.cli")
    sub = ap.add_subparsers(dest="cmd", required=True)
    c = sub.add_parser("caption", help="scan a folder and generate captions")
    c.add_argument("--folder", required=True)
    c.add_argument("--db", default="autopublisher.db")
    c.add_argument("--limit", type=int, default=None)
    c.add_argument("--suggestions", type=int, default=1)
    c.add_argument("--gemini-model", default=DEFAULT_MODEL)
    c.add_argument("--gemini-url", default=DEFAULT_BASE_URL)
    c.add_argument("--no-gemini", action="store_true")
    c.add_argument("--ollama-model", default=None)
    c.add_argument("--ollama-host", default=DEFAULT_HOST)
    a = ap.parse_args(argv)

    if env is not None:
        os.environ.update(env)
    db = Database(a.db)
    try:
        repo, caps = ContentRepository(db), CaptionRepository(db)
        scan = FolderScanner(repo).scan(a.folder)
        print(f"اسکن: {len(scan.new)} جدید، {len(scan.already_known)} قبلی، {len(scan.duplicates)} تکراری، "
              f"{len(scan.errors)} خطا")

        secrets = EnvSecretStore()
        providers = []
        if not a.no_gemini:
            providers.append(GeminiProvider(lambda: secrets.get("GEMINI_API_KEY"), a.gemini_model,
                                            base_url=a.gemini_url))
        if a.ollama_model:
            providers.append(OllamaProvider(a.ollama_model, a.ollama_host))
        if not providers:
            print("هیچ ارائه‌دهنده‌ای تنظیم نشده (GEMINI_API_KEY یا --ollama-model).")
            return 1
        service = CaptionService(repo, caps, ProviderManager(db, providers), SettingsStore(db))

        made = 0
        waiting = None
        for item in repo.list(status="pending", enabled_only=True)[: a.limit]:
            out = service.generate(item.id, a.suggestions)
            print(f"\n== {item.file_name}: {out.state}")
            if out.state == "waiting":
                waiting = out
                print("   ", out.message)
                break
            if out.state in ("ready", "caption_ready"):
                for cid in out.caption_ids:
                    cap = caps.get(cid)
                    made += 1
                    print(f"   [{cap.provider} / {cap.model}]\n{cap.text}")
            else:
                print("   ", out.message)
        if waiting and waiting.retry_at:
            wait = max(0, int(waiting.retry_at - time.time()))
            print(f"\nتلاش بعدی حدود {wait} ثانیه دیگر ممکن است.")
            return 2
        return 0 if made else 1
    finally:
        db.close()


if __name__ == "__main__":
    sys.exit(main())
