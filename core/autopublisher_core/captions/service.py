"""Caption generation workflow: image -> AI -> rules -> repetition check -> review."""
from __future__ import annotations

import os
from dataclasses import dataclass, field

from .. import media
from ..ai.errors import ContentRejected, NoProviderAvailable
from ..ai.manager import ProviderManager
from ..repository import ContentRepository
from ..settings import SettingsStore
from .postprocess import compose
from .prompt import SYSTEM, build_prompt, opening, parse_response
from .repository import CaptionRepository
from . import text as T

AUTO_APPROVE_KEY = "caption.auto_approve"


@dataclass
class GenerationOutcome:
    state: str  # caption_ready | ready | needs_review | waiting | skipped
    caption_ids: list[int] = field(default_factory=list)
    message: str = ""
    retry_at: float | None = None


@dataclass
class BatchSummary:
    processed: int = 0
    ready: int = 0
    needs_review: int = 0
    waiting: bool = False
    retry_at: float | None = None
    message: str = ""


class CaptionService:
    def __init__(self, contents: ContentRepository, captions: CaptionRepository,
                 manager: ProviderManager, settings: SettingsStore, max_attempts: int = 3):
        self.contents = contents
        self.captions = captions
        self.manager = manager
        self.settings = settings
        self.max_attempts = max_attempts

    # -- generation -------------------------------------------------------
    def generate(self, content_id: str, suggestions: int = 1) -> GenerationOutcome:
        c = self.contents.get(content_id)
        if c is None:
            raise KeyError(content_id)
        if c.status in ("published", "publishing"):
            return GenerationOutcome("skipped", message="این محتوا قبلاً منتشر شده یا در حال انتشار است.")
        if c.file_missing or not os.path.exists(c.file_path):
            return self._review(c.id, "فایل پیدا نشد.")
        profile_id, _, profile = self.captions.profile_for_folder(c.folder_id)
        try:
            images = media.prepare_for_ai(c.file_path)
        except media.MediaError as e:
            return self._review(c.id, str(e))

        self.contents.set_status(c.id, "processing")
        history = self.captions.recent_bodies() if profile.avoid_repetition else []
        avoid = [opening(h) for h in history[:5] if opening(h)]
        accepted: list[tuple] = []     # (Composed, similarity, GenerationResult)
        best_similar: tuple | None = None
        feedback: list[str] = []
        no_candidate_reason = ""

        for _ in range(self.max_attempts):
            need = max(1, suggestions - len(accepted))
            prompt = build_prompt(profile, is_video=c.media_type == "video", suggestions=need,
                                  avoid_openings=avoid, feedback=feedback[-4:])
            try:
                res = self.manager.generate(prompt, images, SYSTEM, content_id=c.id)
            except NoProviderAvailable as e:
                if accepted:
                    break
                msg = f"{e.user_message} ({e.technical})" if e.technical else e.user_message
                self.contents.set_status(c.id, "pending", msg)
                return GenerationOutcome("waiting", message=msg, retry_at=e.retry_at)
            except ContentRejected as e:
                return self._review(c.id, e.user_message)

            cands = parse_response(res.text)
            if not cands:
                feedback.append("پاسخ قابل خواندن نبود؛ فقط JSON خواسته‌شده را بده")
                continue
            for body, tags in cands:
                comp = compose(profile, body, tags)
                if comp.violations:
                    feedback.extend(comp.violations)
                    no_candidate_reason = "؛ ".join(sorted(set(comp.violations)))
                    continue
                sim = T.max_similarity(comp.body, history + [a[0].body for a in accepted]) \
                    if profile.avoid_repetition else 0.0
                if sim >= profile.similarity_threshold:
                    feedback.append("بیش از حد شبیه کپشن‌های قبلی بود؛ ساختار و شروع کاملاً متفاوت بنویس")
                    if best_similar is None or sim < best_similar[1]:
                        best_similar = (comp, sim, res)
                    continue
                accepted.append((comp, sim, res))
                if len(accepted) >= suggestions:
                    break
            if len(accepted) >= suggestions:
                break

        if not accepted:
            if best_similar:
                comp, sim, res = best_similar
                cid = self.captions.add_caption(
                    content_id=c.id, profile_id=profile_id, text=comp.text, body_text=comp.body,
                    provider=res.provider, model=res.model, similarity=sim,
                    note="مشابه کپشن‌های قبلی؛ نیازمند بررسی", selected=True)
                self.contents.set_caption_review(c.id, "suggested")
                self.contents.set_status(c.id, "needs_review", "کپشن تولیدشده شبیه کپشن‌های قبلی است.")
                return GenerationOutcome("needs_review", [cid], "کپشن شبیه کپشن‌های قبلی است؛ لطفاً بررسی کنید.")
            return self._review(c.id, "کپشن معتبر تولید نشد: " + (no_candidate_reason or "پاسخ نامعتبر"))

        ids = []
        for i, (comp, sim, res) in enumerate(accepted):
            ids.append(self.captions.add_caption(
                content_id=c.id, profile_id=profile_id, text=comp.text, body_text=comp.body,
                provider=res.provider, model=res.model, similarity=sim, selected=(i == 0)))
        self.captions.select_exclusive(c.id, ids[0])
        if self.settings.get_bool(AUTO_APPROVE_KEY, False):
            self.captions.set_review(ids[0], "approved")
            self.contents.set_caption_review(c.id, "approved")
            self.contents.set_status(c.id, "ready")
            return GenerationOutcome("ready", ids, "کپشن به‌صورت خودکار تأیید شد.")
        self.contents.set_caption_review(c.id, "suggested")
        self.contents.set_status(c.id, "caption_ready")
        return GenerationOutcome("caption_ready", ids, "کپشن آماده بررسی است.")

    def _review(self, content_id: str, msg: str) -> GenerationOutcome:
        self.contents.set_status(content_id, "needs_review", msg)
        return GenerationOutcome("needs_review", message=msg)

    def process_pending(self, limit: int | None = None, suggestions: int = 1) -> BatchSummary:
        """Generate captions for pending contents in queue order. Stops at the first
        'no provider available' so nothing is hammered while quota/internet is down."""
        s = BatchSummary()
        for c in self.contents.list(status="pending", enabled_only=True):
            if c.file_missing:
                continue
            if limit is not None and s.processed >= limit:
                break
            out = self.generate(c.id, suggestions)
            s.processed += 1
            if out.state == "waiting":
                s.waiting, s.retry_at, s.message = True, out.retry_at, out.message
                break
            if out.state in ("ready", "caption_ready"):
                s.ready += 1
            else:
                s.needs_review += 1
        return s

    # -- review actions ---------------------------------------------------
    def approve(self, caption_id: int) -> None:
        cap = self._caption(caption_id)
        self.captions.select_exclusive(cap.content_id, caption_id)
        self.captions.set_review(caption_id, "approved")
        self.contents.set_caption_review(cap.content_id, "approved")
        self.contents.set_status(cap.content_id, "ready")

    def edit(self, caption_id: int, new_text: str, approve: bool = True) -> None:
        new_text = new_text.strip()
        if not new_text:
            raise ValueError("متن کپشن خالی است.")
        if len(new_text) > 2200:
            raise ValueError("کپشن از ۲۲۰۰ نویسه (سقف اینستاگرام) بیشتر است.")
        self._caption(caption_id)
        self.captions.update_text(caption_id, new_text, "ویرایش دستی")
        if approve:
            self.approve(caption_id)

    def reject(self, caption_id: int) -> None:
        cap = self._caption(caption_id)
        self.captions.set_review(caption_id, "rejected")
        self.captions.db.execute("UPDATE captions SET is_selected=0 WHERE id=?", (caption_id,))
        self.contents.set_caption_review(cap.content_id, "none")
        self.contents.set_status(cap.content_id, "pending")

    def _caption(self, caption_id: int):
        cap = self.captions.get(caption_id)
        if cap is None or cap.content_id is None:
            raise KeyError(caption_id)
        return cap
