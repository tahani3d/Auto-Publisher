import os
import shutil
import subprocess
import tempfile
import unittest
from pathlib import Path

from PIL import Image

from autopublisher_core import ContentRepository, Database, FolderScanner


def make_image(path: Path, color=(200, 30, 30), size=(64, 48), fmt=None):
    path.parent.mkdir(parents=True, exist_ok=True)
    Image.new("RGB", size, color).save(path, fmt)
    return path


def make_video(path: Path) -> bool:
    ff = shutil.which("ffmpeg")
    if not ff:
        return False
    path.parent.mkdir(parents=True, exist_ok=True)
    subprocess.run(
        [ff, "-y", "-v", "error", "-f", "lavfi", "-i", "color=c=blue:s=128x96:d=1",
         "-pix_fmt", "yuv420p", str(path)], check=True, timeout=60)
    return path.exists()


class BaseCase(unittest.TestCase):
    def setUp(self):
        self._tmp = tempfile.TemporaryDirectory()
        self.tmp = Path(self._tmp.name)
        self.media_dir = self.tmp / "media"
        self.media_dir.mkdir()
        self.db_path = self.tmp / "app.db"
        self.open()

    def open(self):
        self.db = Database(self.db_path)
        self.repo = ContentRepository(self.db)
        self.scanner = FolderScanner(self.repo)

    def tearDown(self):
        self.db.close()
        self._tmp.cleanup()
