import os
import shutil
import time
import unittest

from autopublisher_core import SortMode
from autopublisher_core.preview import PreviewCache

from helpers import BaseCase, make_image, make_video


class ScanTests(BaseCase):
    def test_detects_images_and_videos_ignores_others(self):
        make_image(self.media_dir / "a.jpg", (1, 2, 3))
        make_image(self.media_dir / "b.PNG", (4, 5, 6), fmt="PNG")
        make_image(self.media_dir / "c.webp", (7, 8, 9), fmt="WEBP")
        make_image(self.media_dir / "d.jpeg", (9, 9, 1), fmt="JPEG")
        (self.media_dir / "notes.txt").write_text("hi")
        (self.media_dir / ".hidden.jpg").write_bytes(b"x")
        has_video = make_video(self.media_dir / "v.mp4")
        res = self.scanner.scan(self.media_dir)
        self.assertEqual(len(res.new), 5 if has_video else 4)
        self.assertEqual(res.skipped_unsupported, 1)
        types = {c.file_name: c.media_type for c in self.repo.list()}
        self.assertEqual(types["a.jpg"], "image")
        if has_video:
            self.assertEqual(types["v.mp4"], "video")
            v = [c for c in self.repo.list() if c.media_type == "video"][0]
            self.assertEqual((v.width, v.height), (128, 96))

    def test_records_metadata_and_unique_ids(self):
        make_image(self.media_dir / "a.jpg", size=(100, 50))
        make_image(self.media_dir / "b.jpg", (0, 0, 255), size=(10, 10))
        self.scanner.scan(self.media_dir)
        items = self.repo.list()
        self.assertEqual(len({c.id for c in items}), 2)
        a = [c for c in items if c.file_name == "a.jpg"][0]
        self.assertEqual((a.width, a.height), (100, 50))
        self.assertGreater(a.size_bytes, 0)
        self.assertEqual(len(a.sha256), 64)
        self.assertEqual(a.status, "pending")
        self.assertTrue(a.added_at)

    def test_natural_name_sort(self):
        for i, n in enumerate(["img10", "img2", "img1"]):
            make_image(self.media_dir / f"{n}.jpg", (i * 50, 0, 0))
        self.scanner.scan(self.media_dir, sort=SortMode.NAME)
        self.assertEqual([c.file_name for c in self.repo.list()], ["img1.jpg", "img2.jpg", "img10.jpg"])

    def test_modified_time_sort(self):
        a = make_image(self.media_dir / "a.jpg", (1, 0, 0))
        b = make_image(self.media_dir / "b.jpg", (2, 0, 0))
        now = time.time()
        os.utime(a, (now, now))          # a is newer
        os.utime(b, (now - 1000, now - 1000))
        self.scanner.scan(self.media_dir, sort=SortMode.MODIFIED)
        self.assertEqual([c.file_name for c in self.repo.list()], ["b.jpg", "a.jpg"])

    def test_rescan_does_not_duplicate(self):
        make_image(self.media_dir / "a.jpg")
        r1 = self.scanner.scan(self.media_dir)
        r2 = self.scanner.scan(self.media_dir)
        self.assertEqual(len(r1.new), 1)
        self.assertEqual(r2.new, [])
        self.assertEqual(len(r2.already_known), 1)
        self.assertEqual(self.repo.count(), 1)

    def test_identical_copy_is_rejected_as_duplicate(self):
        a = make_image(self.media_dir / "a.jpg")
        r1 = self.scanner.scan(self.media_dir)
        shutil.copy(a, self.media_dir / "a_copy.jpg")
        r2 = self.scanner.scan(self.media_dir)
        self.assertEqual(r2.new, [])
        self.assertEqual(len(r2.duplicates), 1)
        self.assertEqual(r2.duplicates[0][1], r1.new[0])
        self.assertEqual(self.repo.count(), 1)

    def test_new_files_detected_and_appended_to_end(self):
        make_image(self.media_dir / "a.jpg", (1, 0, 0))
        make_image(self.media_dir / "b.jpg", (2, 0, 0))
        self.scanner.scan(self.media_dir)
        make_image(self.media_dir / "0_new.jpg", (3, 0, 0))
        r = self.scanner.scan(self.media_dir)
        self.assertEqual(len(r.new), 1)
        names = [c.file_name for c in self.repo.list()]
        self.assertEqual(names, ["a.jpg", "b.jpg", "0_new.jpg"])  # existing order untouched

    def test_renamed_file_is_relocated_not_duplicated(self):
        a = make_image(self.media_dir / "a.jpg")
        r1 = self.scanner.scan(self.media_dir)
        a.rename(self.media_dir / "renamed.jpg")
        r2 = self.scanner.scan(self.media_dir)
        self.assertEqual(r2.new, [])
        self.assertEqual(r2.relocated, r1.new)
        c = self.repo.get(r1.new[0])
        self.assertEqual(c.file_name, "renamed.jpg")
        self.assertEqual(self.repo.count(), 1)

    def test_deleted_file_marked_missing_then_recovered(self):
        a = make_image(self.media_dir / "a.jpg")
        r1 = self.scanner.scan(self.media_dir)
        data = a.read_bytes()
        a.unlink()
        r2 = self.scanner.scan(self.media_dir)
        self.assertEqual(r2.missing, r1.new)
        self.assertTrue(self.repo.get(r1.new[0]).file_missing)
        a.write_bytes(data)
        self.scanner.scan(self.media_dir)
        self.assertFalse(self.repo.get(r1.new[0]).file_missing)

    def test_corrupt_and_empty_files_reported_not_registered(self):
        (self.media_dir / "broken.jpg").write_bytes(b"this is not an image")
        (self.media_dir / "empty.png").write_bytes(b"")
        make_image(self.media_dir / "ok.jpg")
        res = self.scanner.scan(self.media_dir)
        self.assertEqual(len(res.new), 1)
        self.assertEqual(len(res.errors), 2)
        self.assertEqual(self.repo.count(), 1)
        self.assertEqual(len(self.repo.list_errors()), 2)

    def test_missing_folder_reports_error_without_crash(self):
        res = self.scanner.scan(self.tmp / "nope")
        self.assertEqual(len(res.errors), 1)
        self.assertEqual(self.repo.count(), 0)

    def test_recursive_and_non_recursive(self):
        make_image(self.media_dir / "top.jpg", (1, 1, 1))
        make_image(self.media_dir / "sub" / "deep.jpg", (2, 2, 2))
        r = self.scanner.scan(self.media_dir, recursive=False)
        self.assertEqual(len(r.new), 1)
        r = self.scanner.scan(self.media_dir, recursive=True)
        self.assertEqual(len(r.new), 1)
        self.assertEqual(self.repo.count(), 2)

    def test_multiple_folders(self):
        d2 = self.tmp / "media2"
        make_image(self.media_dir / "a.jpg", (1, 1, 1))
        make_image(d2 / "b.jpg", (2, 2, 2))
        self.scanner.scan(self.media_dir)
        self.scanner.scan(d2)
        self.assertEqual(len(self.repo.list_folders()), 2)
        self.assertEqual(self.repo.count(), 2)
        fid = self.repo.list_folders()[1]["id"]
        self.assertEqual([c.file_name for c in self.repo.list(folder_id=fid)], ["b.jpg"])

    def test_data_persists_after_restart(self):
        make_image(self.media_dir / "a.jpg")
        r = self.scanner.scan(self.media_dir)
        self.db.close()
        self.open()
        self.assertEqual(self.repo.count(), 1)
        self.assertEqual(self.repo.list()[0].id, r.new[0])
        again = self.scanner.scan(self.media_dir)
        self.assertEqual(again.new, [])  # no re-registration after restart


class QueueControlTests(BaseCase):
    def setUp(self):
        super().setUp()
        for i in range(4):
            make_image(self.media_dir / f"p{i}.jpg", (i * 60, 10, 10))
        self.scanner.scan(self.media_dir)
        self.ids = [c.id for c in self.repo.list()]

    def names(self):
        return [c.file_name for c in self.repo.list()]

    def test_move(self):
        self.repo.move(self.ids[3], 1)
        self.assertEqual(self.names(), ["p3.jpg", "p0.jpg", "p1.jpg", "p2.jpg"])
        self.repo.move(self.ids[3], 99)
        self.assertEqual(self.names()[-1], "p3.jpg")

    def test_reorder_validates(self):
        self.repo.reorder(list(reversed(self.ids)))
        self.assertEqual(self.names(), ["p3.jpg", "p2.jpg", "p1.jpg", "p0.jpg"])
        with self.assertRaises(ValueError):
            self.repo.reorder(self.ids[:2])

    def test_remove_and_orders_stay_contiguous(self):
        self.assertTrue(self.repo.remove(self.ids[1]))
        self.assertEqual(self.names(), ["p0.jpg", "p2.jpg", "p3.jpg"])
        self.assertEqual([c.sort_order for c in self.repo.list()], [1, 2, 3])
        self.assertFalse(self.repo.remove(self.ids[1]))

    def test_removed_file_can_be_rescanned_as_new(self):
        self.repo.remove(self.ids[0])
        r = self.scanner.scan(self.media_dir)
        self.assertEqual(len(r.new), 1)

    def test_enable_disable(self):
        self.repo.set_enabled(self.ids[0], False)
        self.assertEqual(len(self.repo.list(enabled_only=True)), 3)
        self.assertFalse(self.repo.get(self.ids[0]).enabled)

    def test_status_validation(self):
        self.repo.set_status(self.ids[0], "paused")
        self.assertEqual(self.repo.get(self.ids[0]).status, "paused")
        with self.assertRaises(ValueError):
            self.repo.set_status(self.ids[0], "bogus")


class PreviewTests(BaseCase):
    def test_image_thumbnail_created_and_cached(self):
        from PIL import Image
        make_image(self.media_dir / "big.jpg", size=(1600, 1200))
        self.scanner.scan(self.media_dir)
        c = self.repo.list()[0]
        cache = PreviewCache(self.tmp / "thumbs")
        p = cache.get(c, 320)
        self.assertIsNotNone(p)
        with Image.open(p) as im:
            self.assertLessEqual(max(im.size), 320)
        self.assertEqual(cache.get(c, 320), p)

    def test_video_thumbnail(self):
        if not make_video(self.media_dir / "v.mp4"):
            self.skipTest("ffmpeg not available")
        self.scanner.scan(self.media_dir)
        c = self.repo.list()[0]
        p = PreviewCache(self.tmp / "thumbs").get(c)
        self.assertIsNotNone(p)
        self.assertTrue(p.exists())

    def test_video_without_ffmpeg_returns_none(self):
        from unittest import mock
        if not make_video(self.media_dir / "v.mp4"):
            self.skipTest("ffmpeg not available")
        self.scanner.scan(self.media_dir)
        c = self.repo.list()[0]
        with mock.patch("autopublisher_core.media.shutil.which", return_value=None):
            self.assertIsNone(PreviewCache(self.tmp / "t2").get(c))


if __name__ == "__main__":
    unittest.main()
