"""Folder scanning: detect media, register new files, avoid duplicates."""
from __future__ import annotations

import enum
import os
from dataclasses import dataclass, field
from pathlib import Path

from . import media
from .repository import ContentRepository, normalize_path


class SortMode(str, enum.Enum):
    NAME = "name"          # natural order: img2 before img10
    MODIFIED = "modified"  # oldest modification time first


@dataclass
class ScanResult:
    new: list[str] = field(default_factory=list)                 # content ids added
    already_known: list[str] = field(default_factory=list)       # paths already registered
    duplicates: list[tuple[str, str]] = field(default_factory=list)  # (path, existing content id)
    relocated: list[str] = field(default_factory=list)           # content ids whose file moved/renamed
    missing: list[str] = field(default_factory=list)             # content ids whose file vanished
    errors: list[tuple[str, str]] = field(default_factory=list)  # (path, message)
    skipped_unsupported: int = 0


class FolderScanner:
    def __init__(self, repo: ContentRepository):
        self.repo = repo

    def scan(self, folder: str | Path, *, recursive: bool = True,
             sort: SortMode = SortMode.NAME) -> ScanResult:
        folder = Path(folder)
        res = ScanResult()
        if not folder.is_dir():
            msg = f"پوشه پیدا نشد: {folder}"
            self.repo.log_error("scanner", msg, f"not a directory: {folder}")
            res.errors.append((str(folder), msg))
            return res

        folder_id = self.repo.add_folder(folder, recursive)
        found = self._collect(folder, recursive, res)
        found.sort(key=self._sort_key(sort))

        seen_paths: set[str] = set()
        for path in found:
            norm = normalize_path(path)
            seen_paths.add(norm)
            self._register(path, norm, folder_id, res)

        self._mark_missing(folder_id, norm_root=normalize_path(folder), seen=seen_paths, res=res)
        self.repo.touch_folder_scan(folder_id)
        return res

    # -- internals --------------------------------------------------------
    def _collect(self, folder: Path, recursive: bool, res: ScanResult) -> list[Path]:
        out: list[Path] = []
        for root, dirs, files in os.walk(folder, followlinks=False):
            dirs[:] = sorted(d for d in dirs if not d.startswith(".")) if recursive else []
            for name in files:
                if name.startswith((".", "~")):
                    continue
                p = Path(root) / name
                if media.media_type_for(p) is None:
                    res.skipped_unsupported += 1
                    continue
                out.append(p)
        return out

    @staticmethod
    def _sort_key(sort: SortMode):
        if sort == SortMode.MODIFIED:
            return lambda p: (p.stat().st_mtime, media.natural_key(p.name))
        return lambda p: (media.natural_key(str(p.parent)), media.natural_key(p.name))

    def _register(self, path: Path, norm: str, folder_id: int, res: ScanResult) -> None:
        existing = self.repo.find_by_path(norm)
        if existing:
            if existing.file_missing:
                self.repo.set_missing(existing.id, False)
            res.already_known.append(norm)
            return
        try:
            size = path.stat().st_size
            if size == 0:
                raise ValueError("فایل خالی است")
            kind = media.media_type_for(path)
            if kind == "image":
                media.validate_image(path)  # rejects corrupt / renamed non-images
            digest = media.sha256_of(path)
        except Exception as exc:  # unreadable, corrupt, permission denied...
            msg = f"فایل قابل استفاده نیست: {path.name}"
            self.repo.log_error("scanner", msg, repr(exc))
            res.errors.append((str(path), msg))
            return

        same = self.repo.find_by_hash(digest)
        if same:
            if not os.path.exists(same.file_path):
                # same bytes, old path gone => the file was moved/renamed
                self.repo.relocate(same.id, norm, folder_id)
                res.relocated.append(same.id)
            else:
                res.duplicates.append((norm, same.id))
            return

        dims = media.image_size(path) if kind == "image" else media.video_size(path)
        cid = self.repo.insert_content(
            folder_id=folder_id, file_name=path.name, file_path=norm, media_type=kind,
            extension=path.suffix.lower(), size_bytes=size, sha256=digest,
            width=dims[0] if dims else None, height=dims[1] if dims else None,
            sort_order=self.repo.next_sort_order(),
        )
        res.new.append(cid)

    def _mark_missing(self, folder_id: int, norm_root: str, seen: set[str], res: ScanResult) -> None:
        for c in self.repo.list(folder_id=folder_id):
            gone = c.file_path not in seen and not os.path.exists(c.file_path)
            if gone and not c.file_missing:
                self.repo.set_missing(c.id, True)
                res.missing.append(c.id)
