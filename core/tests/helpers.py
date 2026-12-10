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


from autopublisher_core import SettingsStore  # noqa: E402
from autopublisher_core.ai import ProviderManager  # noqa: E402
from autopublisher_core.captions import CaptionRepository, CaptionService  # noqa: E402

from fakes import FakeClock, ScriptedProvider  # noqa: E402


class ServiceCase(BaseCase):
    """BaseCase + caption stack wired to a scripted provider and a fake clock."""

    def open(self):
        super().open()
        self.clock = FakeClock()
        self.settings = SettingsStore(self.db)
        self.caps = CaptionRepository(self.db)
        self.set_providers(ScriptedProvider("p"))

    def set_providers(self, *providers):
        self.providers = providers
        self.provider = providers[0]
        self.manager = ProviderManager(self.db, list(providers), clock=self.clock)
        self.service = CaptionService(self.repo, self.caps, self.manager, self.settings)

    def add_images(self, n=1, prefix="img"):
        for i in range(n):
            make_image(self.media_dir / f"{prefix}{i}.jpg", (i * 40 % 255, 90, 160 - i * 5))
        self.scanner.scan(self.media_dir)
        return [c.id for c in self.repo.list()]
