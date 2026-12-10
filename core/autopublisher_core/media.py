"""Media detection, hashing, metadata and preview (thumbnail) generation."""
from __future__ import annotations

import hashlib
import re
import shutil
import subprocess
from pathlib import Path

IMAGE_EXTENSIONS = {".jpg", ".jpeg", ".png", ".webp"}
VIDEO_EXTENSIONS = {".mp4"}


def media_type_for(path: str | Path) -> str | None:
    ext = Path(path).suffix.lower()
    if ext in IMAGE_EXTENSIONS:
        return "image"
    if ext in VIDEO_EXTENSIONS:
        return "video"
    return None


def sha256_of(path: str | Path, chunk: int = 1024 * 1024) -> str:
    h = hashlib.sha256()
    with open(path, "rb") as f:
        while block := f.read(chunk):
            h.update(block)
    return h.hexdigest()


def natural_key(name: str):
    """'img2' < 'img10' ordering."""
    return [int(t) if t.isdigit() else t.lower() for t in re.split(r"(\d+)", name)]


def image_size(path: str | Path) -> tuple[int, int] | None:
    try:
        from PIL import Image

        with Image.open(path) as im:
            return im.size
    except Exception:
        return None


def validate_image(path: str | Path) -> None:
    """Raise if the file is not a decodable image (corrupt/renamed file)."""
    from PIL import Image

    with Image.open(path) as im:
        im.verify()


def video_size(path: str | Path) -> tuple[int, int] | None:
    ffprobe = shutil.which("ffprobe")
    if not ffprobe:
        return None
    try:
        out = subprocess.run(
            [ffprobe, "-v", "error", "-select_streams", "v:0", "-show_entries",
             "stream=width,height", "-of", "csv=p=0", str(path)],
            capture_output=True, text=True, timeout=30, check=True,
        ).stdout.strip()
        w, h = out.split(",")[:2]
        return int(w), int(h)
    except Exception:
        return None


def make_thumbnail(path: str | Path, out_path: str | Path, max_side: int = 320) -> bool:
    """Create a JPEG preview. Returns True on success, False if impossible.

    Images use Pillow. Videos need ffmpeg on PATH (first frame); without it
    this returns False and the UI must show a placeholder (no fake preview).
    """
    out_path = Path(out_path)
    out_path.parent.mkdir(parents=True, exist_ok=True)
    kind = media_type_for(path)
    try:
        if kind == "image":
            from PIL import Image, ImageOps

            with Image.open(path) as im:
                im = ImageOps.exif_transpose(im)
                im.thumbnail((max_side, max_side))
                im.convert("RGB").save(out_path, "JPEG", quality=85)
            return True
        if kind == "video":
            ffmpeg = shutil.which("ffmpeg")
            if not ffmpeg:
                return False
            subprocess.run(
                [ffmpeg, "-y", "-v", "error", "-i", str(path), "-frames:v", "1",
                 "-vf", f"scale='min({max_side},iw)':-2", str(out_path)],
                capture_output=True, timeout=60, check=True,
            )
            return out_path.exists() and out_path.stat().st_size > 0
    except Exception:
        return False
    return False


# ---- images for AI ---------------------------------------------------------
class MediaError(Exception):
    pass


def _to_jpeg_bytes(im, max_side: int) -> bytes:
    import io
    from PIL import ImageOps

    im = ImageOps.exif_transpose(im).convert("RGB")
    im.thumbnail((max_side, max_side))
    buf = io.BytesIO()
    im.save(buf, "JPEG", quality=85)
    return buf.getvalue()


def prepare_for_ai(path: str | Path, max_side: int = 1024, video_frames: int = 3) -> list[bytes]:
    """JPEG bytes to send to an AI service. Downscaled to limit data sent externally.

    Images -> one JPEG. Videos -> up to `video_frames` evenly spaced frames (needs ffmpeg).
    """
    import io

    from PIL import Image

    p = Path(path)
    if not p.exists():
        raise MediaError("فایل پیدا نشد.")
    kind = media_type_for(p)
    if kind == "image":
        try:
            with Image.open(p) as im:
                return [_to_jpeg_bytes(im, max_side)]
        except Exception as e:
            raise MediaError(f"تصویر قابل خواندن نیست: {e}") from None
    if kind == "video":
        ffmpeg = shutil.which("ffmpeg")
        if not ffmpeg:
            raise MediaError("برای تحلیل ویدئو، ffmpeg لازم است و نصب نشده است.")
        duration = _video_duration(p)
        times = [0.0] if not duration else [duration * f for f in
                                            [(i + 0.5) / video_frames for i in range(video_frames)]]
        frames: list[bytes] = []
        for t in times:
            try:
                out = subprocess.run(
                    [ffmpeg, "-v", "error", "-ss", f"{t:.2f}", "-i", str(p), "-frames:v", "1",
                     "-f", "image2pipe", "-vcodec", "mjpeg", "pipe:1"],
                    capture_output=True, timeout=60, check=True).stdout
                if out:
                    with Image.open(io.BytesIO(out)) as im:
                        frames.append(_to_jpeg_bytes(im, max_side))
            except Exception:
                continue
        if not frames:
            raise MediaError("از ویدئو فریمی استخراج نشد.")
        return frames
    raise MediaError("نوع فایل پشتیبانی نمی‌شود.")


def _video_duration(path: Path) -> float | None:
    ffprobe = shutil.which("ffprobe")
    if not ffprobe:
        return None
    try:
        out = subprocess.run(
            [ffprobe, "-v", "error", "-show_entries", "format=duration", "-of", "csv=p=0", str(path)],
            capture_output=True, text=True, timeout=30, check=True).stdout.strip()
        return float(out)
    except Exception:
        return None
