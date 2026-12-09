"""Preview (thumbnail) cache for registered contents."""
from __future__ import annotations

from pathlib import Path

from . import media
from .repository import Content


class PreviewCache:
    def __init__(self, cache_dir: str | Path):
        self.dir = Path(cache_dir)

    def path_for(self, content: Content) -> Path:
        return self.dir / f"{content.sha256[:16]}.jpg"

    def get(self, content: Content, max_side: int = 320) -> Path | None:
        """Return the thumbnail path, creating it if needed; None if impossible."""
        out = self.path_for(content)
        if out.exists():
            return out
        ok = media.make_thumbnail(content.file_path, out, max_side)
        return out if ok else None
