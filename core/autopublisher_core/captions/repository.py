"""DB access for caption profiles and caption history."""
from __future__ import annotations

from dataclasses import dataclass

from ..database import Database, utc_now
from .profiles import CaptionProfile

DEFAULT_PROFILE_NAME = "پیش‌فرض"


@dataclass
class StoredCaption:
    id: int
    content_id: str | None
    profile_id: int | None
    text: str
    body_text: str
    provider: str
    model: str | None
    similarity: float | None
    review_status: str
    is_selected: bool
    note: str | None
    created_at: str


def _cap(r) -> StoredCaption:
    return StoredCaption(r["id"], r["content_id"], r["profile_id"], r["text"], r["body_text"],
                         r["provider"], r["model"], r["similarity"], r["review_status"],
                         bool(r["is_selected"]), r["note"], r["created_at"])


class CaptionRepository:
    def __init__(self, db: Database):
        self.db = db

    # -- profiles ---------------------------------------------------------
    def create_profile(self, name: str, profile: CaptionProfile | None = None,
                       make_default: bool = False) -> int:
        profile = profile or CaptionProfile()
        profile.validate()
        now = utc_now()
        with self.db.transaction() as conn:
            if make_default:
                conn.execute("UPDATE caption_profiles SET is_default=0")
            cur = conn.execute(
                "INSERT INTO caption_profiles(name, config, is_default, created_at, updated_at) VALUES (?,?,?,?,?)",
                (name, profile.to_json(), int(make_default), now, now))
            return cur.lastrowid

    def update_profile(self, profile_id: int, profile: CaptionProfile) -> None:
        profile.validate()
        self.db.execute("UPDATE caption_profiles SET config=?, updated_at=? WHERE id=?",
                        (profile.to_json(), utc_now(), profile_id))

    def get_profile(self, profile_id: int) -> tuple[int, str, CaptionProfile] | None:
        r = self.db.query_one("SELECT * FROM caption_profiles WHERE id=?", (profile_id,))
        return (r["id"], r["name"], CaptionProfile.from_json(r["config"])) if r else None

    def list_profiles(self) -> list[tuple[int, str, bool]]:
        return [(r["id"], r["name"], bool(r["is_default"]))
                for r in self.db.query("SELECT id,name,is_default FROM caption_profiles ORDER BY id")]

    def delete_profile(self, profile_id: int) -> None:
        r = self.db.query_one("SELECT is_default FROM caption_profiles WHERE id=?", (profile_id,))
        if r and r["is_default"]:
            raise ValueError("پروفایل پیش‌فرض قابل حذف نیست.")
        self.db.execute("DELETE FROM caption_profiles WHERE id=?", (profile_id,))

    def ensure_default(self) -> tuple[int, str, CaptionProfile]:
        r = self.db.query_one("SELECT id FROM caption_profiles WHERE is_default=1")
        if not r:
            pid = self.create_profile(DEFAULT_PROFILE_NAME, CaptionProfile(), make_default=True)
        else:
            pid = r["id"]
        return self.get_profile(pid)

    def set_folder_profile(self, folder_id: int, profile_id: int | None) -> None:
        self.db.execute("UPDATE folders SET profile_id=? WHERE id=?", (profile_id, folder_id))

    def profile_for_folder(self, folder_id: int | None) -> tuple[int, str, CaptionProfile]:
        if folder_id is not None:
            r = self.db.query_one("SELECT profile_id FROM folders WHERE id=?", (folder_id,))
            if r and r["profile_id"]:
                got = self.get_profile(r["profile_id"])
                if got:
                    return got
        return self.ensure_default()

    # -- captions ---------------------------------------------------------
    def add_caption(self, *, content_id, profile_id, text, body_text, provider, model,
                    similarity, note=None, selected=False) -> int:
        cur = self.db.execute(
            "INSERT INTO captions(content_id, profile_id, text, body_text, provider, model, similarity,"
            " review_status, is_selected, note, created_at) VALUES (?,?,?,?,?,?,?,?,?,?,?)",
            (content_id, profile_id, text, body_text, provider, model, similarity,
             "suggested", int(selected), note, utc_now()))
        return cur.lastrowid

    def get(self, caption_id: int) -> StoredCaption | None:
        r = self.db.query_one("SELECT * FROM captions WHERE id=?", (caption_id,))
        return _cap(r) if r else None

    def for_content(self, content_id: str) -> list[StoredCaption]:
        return [_cap(r) for r in self.db.query(
            "SELECT * FROM captions WHERE content_id=? ORDER BY id", (content_id,))]

    def selected_for_content(self, content_id: str) -> StoredCaption | None:
        r = self.db.query_one(
            "SELECT * FROM captions WHERE content_id=? AND is_selected=1 ORDER BY id DESC LIMIT 1", (content_id,))
        return _cap(r) if r else None

    def recent_bodies(self, limit: int = 200) -> list[str]:
        return [r["body_text"] for r in self.db.query(
            "SELECT body_text FROM captions ORDER BY id DESC LIMIT ?", (limit,))]

    def set_review(self, caption_id: int, status: str) -> None:
        self.db.execute("UPDATE captions SET review_status=? WHERE id=?", (status, caption_id))

    def select_exclusive(self, content_id: str, caption_id: int) -> None:
        with self.db.transaction() as conn:
            conn.execute("UPDATE captions SET is_selected=0 WHERE content_id=?", (content_id,))
            conn.execute("UPDATE captions SET is_selected=1 WHERE id=?", (caption_id,))

    def update_text(self, caption_id: int, text: str, note: str) -> None:
        self.db.execute("UPDATE captions SET text=?, note=? WHERE id=?", (text, note, caption_id))
