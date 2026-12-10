"""Data access for folders and contents (no UI, no network)."""
from __future__ import annotations

import os
import uuid
from dataclasses import dataclass
from pathlib import Path

from .database import Database, utc_now

STATUSES = (
    "pending", "processing", "caption_ready", "ready", "publishing",
    "published", "failed", "needs_review", "paused",
)


def normalize_path(path: str | Path) -> str:
    return os.path.normcase(os.path.abspath(str(path)))


@dataclass
class Content:
    id: str
    folder_id: int | None
    file_name: str
    file_path: str
    media_type: str
    extension: str
    size_bytes: int
    sha256: str
    width: int | None
    height: int | None
    added_at: str
    sort_order: int
    status: str
    enabled: bool
    file_missing: bool
    error_message: str | None
    caption_review: str = "none"   # none | suggested | approved

    @classmethod
    def from_row(cls, r) -> "Content":
        return cls(
            id=r["id"], folder_id=r["folder_id"], file_name=r["file_name"],
            file_path=r["file_path"], media_type=r["media_type"], extension=r["extension"],
            size_bytes=r["size_bytes"], sha256=r["sha256"], width=r["width"],
            height=r["height"], added_at=r["added_at"], sort_order=r["sort_order"],
            status=r["status"], enabled=bool(r["enabled"]),
            file_missing=bool(r["file_missing"]), error_message=r["error_message"],
            caption_review=r["caption_review"],
        )


class ContentRepository:
    def __init__(self, db: Database):
        self.db = db

    # -- folders ----------------------------------------------------------
    def add_folder(self, path: str | Path, recursive: bool = True) -> int:
        norm = normalize_path(path)
        row = self.db.query_one("SELECT id FROM folders WHERE path=?", (norm,))
        if row:
            return row["id"]
        cur = self.db.execute(
            "INSERT INTO folders(path, recursive, added_at) VALUES (?,?,?)",
            (norm, int(recursive), utc_now()),
        )
        return cur.lastrowid

    def list_folders(self):
        return self.db.query("SELECT * FROM folders ORDER BY id")

    def get_folder(self, folder_id: int):
        return self.db.query_one("SELECT * FROM folders WHERE id=?", (folder_id,))

    def remove_folder(self, folder_id: int) -> None:
        """Removes the folder registration only; its contents stay in the DB."""
        self.db.execute("DELETE FROM folders WHERE id=?", (folder_id,))

    def touch_folder_scan(self, folder_id: int) -> None:
        self.db.execute("UPDATE folders SET last_scan_at=? WHERE id=?", (utc_now(), folder_id))

    # -- contents ---------------------------------------------------------
    def next_sort_order(self) -> int:
        row = self.db.query_one("SELECT COALESCE(MAX(sort_order), 0) AS m FROM contents")
        return row["m"] + 1

    def insert_content(self, *, folder_id, file_name, file_path, media_type, extension,
                       size_bytes, sha256, width, height, sort_order) -> str:
        cid = str(uuid.uuid4())
        self.db.execute(
            """INSERT INTO contents(id, folder_id, file_name, file_path, media_type, extension,
               size_bytes, sha256, width, height, added_at, sort_order)
               VALUES (?,?,?,?,?,?,?,?,?,?,?,?)""",
            (cid, folder_id, file_name, file_path, media_type, extension,
             size_bytes, sha256, width, height, utc_now(), sort_order),
        )
        return cid

    def get(self, content_id: str) -> Content | None:
        r = self.db.query_one("SELECT * FROM contents WHERE id=?", (content_id,))
        return Content.from_row(r) if r else None

    def find_by_path(self, path: str | Path) -> Content | None:
        r = self.db.query_one("SELECT * FROM contents WHERE file_path=?", (normalize_path(path),))
        return Content.from_row(r) if r else None

    def find_by_hash(self, sha256: str) -> Content | None:
        r = self.db.query_one("SELECT * FROM contents WHERE sha256=?", (sha256,))
        return Content.from_row(r) if r else None

    def list(self, *, status: str | None = None, enabled_only: bool = False,
             folder_id: int | None = None) -> list[Content]:
        sql, params = "SELECT * FROM contents WHERE 1=1", []
        if status:
            sql += " AND status=?"; params.append(status)
        if enabled_only:
            sql += " AND enabled=1"
        if folder_id is not None:
            sql += " AND folder_id=?"; params.append(folder_id)
        sql += " ORDER BY sort_order"
        return [Content.from_row(r) for r in self.db.query(sql, params)]

    def count(self) -> int:
        return self.db.query_one("SELECT COUNT(*) AS c FROM contents")["c"]

    def relocate(self, content_id: str, new_path: str, folder_id: int | None) -> None:
        self.db.execute(
            "UPDATE contents SET file_path=?, file_name=?, folder_id=?, file_missing=0 WHERE id=?",
            (new_path, os.path.basename(new_path), folder_id, content_id),
        )

    def set_missing(self, content_id: str, missing: bool) -> None:
        self.db.execute("UPDATE contents SET file_missing=? WHERE id=?", (int(missing), content_id))

    def set_status(self, content_id: str, status: str, error: str | None = None) -> None:
        if status not in STATUSES:
            raise ValueError(f"unknown status: {status}")
        self.db.execute(
            "UPDATE contents SET status=?, error_message=? WHERE id=?", (status, error, content_id)
        )

    def set_caption_review(self, content_id: str, review: str) -> None:
        if review not in ("none", "suggested", "approved"):
            raise ValueError(review)
        self.db.execute("UPDATE contents SET caption_review=? WHERE id=?", (review, content_id))

    def set_enabled(self, content_id: str, enabled: bool) -> None:
        """Enable/disable publishing of one item without deleting it."""
        self.db.execute("UPDATE contents SET enabled=? WHERE id=?", (int(enabled), content_id))

    def remove(self, content_id: str) -> bool:
        cur = self.db.execute("DELETE FROM contents WHERE id=?", (content_id,))
        self._renumber()
        return cur.rowcount > 0

    # -- ordering ---------------------------------------------------------
    def _renumber(self) -> None:
        ids = [r["id"] for r in self.db.query("SELECT id FROM contents ORDER BY sort_order, added_at")]
        self._write_order(ids)

    def _write_order(self, ids: list[str]) -> None:
        with self.db.transaction() as conn:
            # two-phase to keep sort_order values free of collisions during update
            for i, cid in enumerate(ids, start=1):
                conn.execute("UPDATE contents SET sort_order=? WHERE id=?", (-i, cid))
            conn.execute("UPDATE contents SET sort_order = -sort_order WHERE sort_order < 0")

    def move(self, content_id: str, new_position: int) -> None:
        """Move an item to a 1-based position in the publishing order."""
        ids = [r["id"] for r in self.db.query("SELECT id FROM contents ORDER BY sort_order")]
        if content_id not in ids:
            raise KeyError(content_id)
        ids.remove(content_id)
        new_position = max(1, min(new_position, len(ids) + 1))
        ids.insert(new_position - 1, content_id)
        self._write_order(ids)

    def reorder(self, ordered_ids: list[str]) -> None:
        """Set a complete explicit order. Must contain exactly all existing ids."""
        existing = {r["id"] for r in self.db.query("SELECT id FROM contents")}
        if set(ordered_ids) != existing or len(ordered_ids) != len(existing):
            raise ValueError("ordered_ids must contain every content id exactly once")
        self._write_order(ordered_ids)

    # -- errors -----------------------------------------------------------
    def log_error(self, source: str, user_message: str, technical: str | None = None,
                  content_id: str | None = None) -> None:
        self.db.execute(
            "INSERT INTO error_log(created_at, source, user_message, technical_details, content_id)"
            " VALUES (?,?,?,?,?)",
            (utc_now(), source, user_message, technical, content_id),
        )

    def list_errors(self):
        return self.db.query("SELECT * FROM error_log ORDER BY id DESC")
