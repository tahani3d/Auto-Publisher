import os
import unittest

from PIL import Image
import io

from autopublisher_core.ai.errors import ContentRejected, NetworkError
from autopublisher_core.captions import CaptionProfile

from fakes import ScriptedProvider, caps_json
from helpers import ServiceCase, make_image, make_video

GOOD = caps_json(("کیف چرمی زیبا برای استفاده روزانه، همین حالا سفارش بدید", ["چرم", "کیف", "مد"]))


class GenerationFlowTests(ServiceCase):
    def test_happy_path_saves_caption_with_provenance(self):
        (cid,) = self.add_images(1)
        self.set_providers(ScriptedProvider("p", [GOOD]))
        out = self.service.generate(cid)
        self.assertEqual(out.state, "caption_ready")
        c = self.repo.get(cid)
        self.assertEqual((c.status, c.caption_review), ("caption_ready", "suggested"))
        cap = self.caps.selected_for_content(cid)
        self.assertEqual((cap.provider, cap.model), ("p", "m-p"))
        self.assertIn("#چرم", cap.text)
        self.assertIn("کیف چرمی", cap.text)
        self.assertEqual(self.provider.calls, 1)

    def test_images_sent_are_downscaled_jpeg(self):
        make_image(self.media_dir / "big.jpg", size=(3000, 2000))
        self.scanner.scan(self.media_dir)
        cid = self.repo.list()[0].id
        self.set_providers(ScriptedProvider("p", [GOOD]))
        self.service.generate(cid)
        (img,) = self.provider.last_images
        self.assertTrue(img.startswith(b"\xff\xd8"))
        with Image.open(io.BytesIO(img)) as im:
            self.assertLessEqual(max(im.size), 1024)

    def test_auto_approve_setting(self):
        (cid,) = self.add_images(1)
        self.set_providers(ScriptedProvider("p", [GOOD]))
        self.settings.set_bool("caption.auto_approve", True)
        out = self.service.generate(cid)
        self.assertEqual(out.state, "ready")
        c = self.repo.get(cid)
        self.assertEqual((c.status, c.caption_review), ("ready", "approved"))

    def test_review_actions(self):
        (cid,) = self.add_images(1)
        self.set_providers(ScriptedProvider("p", [GOOD]))
        capid = self.service.generate(cid).caption_ids[0]
        self.service.approve(capid)
        c = self.repo.get(cid)
        self.assertEqual((c.status, c.caption_review), ("ready", "approved"))
        self.service.edit(capid, "متن ویرایش‌شده توسط کاربر")
        self.assertEqual(self.caps.get(capid).text, "متن ویرایش‌شده توسط کاربر")
        self.assertEqual(self.caps.get(capid).note, "ویرایش دستی")
        with self.assertRaises(ValueError):
            self.service.edit(capid, "   ")
        with self.assertRaises(ValueError):
            self.service.edit(capid, "الف" * 2201)
        self.service.reject(capid)
        c = self.repo.get(cid)
        self.assertEqual((c.status, c.caption_review), ("pending", "none"))
        self.assertIsNone(self.caps.selected_for_content(cid))

    def test_multiple_suggestions(self):
        (cid,) = self.add_images(1)
        two = caps_json(("کیف چرمی دست‌دوز با دوخت محکم", ["الف"]), ("امروز یک پیشنهاد کاملاً متفاوت داریم", ["ب"]))
        self.set_providers(ScriptedProvider("p", [two]))
        out = self.service.generate(cid, suggestions=2)
        self.assertEqual(len(out.caption_ids), 2)
        self.assertEqual(len(self.caps.for_content(cid)), 2)
        self.assertEqual(self.caps.selected_for_content(cid).id, out.caption_ids[0])

    def test_regenerate_keeps_history_but_one_selected(self):
        (cid,) = self.add_images(1)
        second = caps_json(("متن کاملاً دیگری درباره همین عکس نوشته شد", ["ج"]))
        self.set_providers(ScriptedProvider("p", [GOOD, second]))
        self.service.generate(cid)
        self.service.generate(cid)
        self.assertEqual(len(self.caps.for_content(cid)), 2)
        self.assertEqual(sum(c.is_selected for c in self.caps.for_content(cid)), 1)

    def test_contact_info_appended_and_invented_phone_rejected(self):
        (cid,) = self.add_images(1)
        pid, _, prof = self.caps.ensure_default()
        prof.phone, prof.address = "09121234567", "تهران"
        self.caps.update_profile(pid, prof)
        bad = caps_json(("زنگ بزنید ۰۹۳۵۱۱۱۲۲۳۳ کیف عالی", []))
        self.set_providers(ScriptedProvider("p", [bad, GOOD]))
        out = self.service.generate(cid)
        self.assertEqual(out.state, "caption_ready")
        cap = self.caps.selected_for_content(cid)
        self.assertIn("09121234567", cap.text)
        self.assertNotIn("0935", cap.text)
        self.assertEqual(self.provider.calls, 2)

    def test_banned_word_triggers_regeneration_with_feedback(self):
        (cid,) = self.add_images(1)
        pid, _, prof = self.caps.ensure_default()
        prof.banned_words = ["ارزان"]
        self.caps.update_profile(pid, prof)
        bad = caps_json(("کیف ارزان و عالی", []))
        self.set_providers(ScriptedProvider("p", [bad, GOOD]))
        self.assertEqual(self.service.generate(cid).state, "caption_ready")
        self.assertIn("کلمه ممنوع", self.provider.prompts[1])

    def test_always_invalid_ends_in_needs_review_without_saved_caption(self):
        (cid,) = self.add_images(1)
        pid, _, prof = self.caps.ensure_default()
        prof.banned_words = ["ارزان"]
        self.caps.update_profile(pid, prof)
        self.set_providers(ScriptedProvider("p", [caps_json(("کیف ارزان", []))]))
        out = self.service.generate(cid)
        self.assertEqual(out.state, "needs_review")
        self.assertEqual(self.provider.calls, 3)
        self.assertEqual(self.repo.get(cid).status, "needs_review")
        self.assertEqual(self.caps.for_content(cid), [])

    def test_garbage_response_is_not_accepted_as_caption(self):
        (cid,) = self.add_images(1)
        self.set_providers(ScriptedProvider("p", ['{"captions": []}']))
        self.assertEqual(self.service.generate(cid).state, "needs_review")
        self.assertEqual(self.caps.for_content(cid), [])


class RepetitionTests(ServiceCase):
    def test_second_content_with_same_text_is_regenerated(self):
        a, b = self.add_images(2)
        same = caps_json(("کیف چرمی زیبا برای استفاده روزانه عالی است", []))
        other = caps_json(("امروز با یک پیشنهاد کاملاً تازه برگشتیم", []))
        self.set_providers(ScriptedProvider("p", [same, same, other]))
        self.service.generate(a)
        out = self.service.generate(b)
        self.assertEqual(out.state, "caption_ready")
        self.assertEqual(self.provider.calls, 3)
        self.assertIn("شبیه", self.provider.prompts[2])
        self.assertIn("کیف چرمی زیبا", self.provider.prompts[1])  # earlier opening passed as "avoid"
        self.assertIn("تازه", self.caps.selected_for_content(b).text)

    def test_unavoidable_repetition_is_flagged_for_review(self):
        a, b = self.add_images(2)
        same = caps_json(("کیف چرمی زیبا برای استفاده روزانه عالی است", []))
        self.set_providers(ScriptedProvider("p", [same]))
        self.service.generate(a)
        out = self.service.generate(b)
        self.assertEqual(out.state, "needs_review")
        self.assertEqual(self.repo.get(b).status, "needs_review")
        cap = self.caps.selected_for_content(b)
        self.assertIn("مشابه", cap.note)
        self.assertGreaterEqual(cap.similarity, 0.55)

    def test_repetition_check_can_be_disabled(self):
        a, b = self.add_images(2)
        pid, _, prof = self.caps.ensure_default()
        prof.avoid_repetition = False
        self.caps.update_profile(pid, prof)
        same = caps_json(("کیف چرمی زیبا برای استفاده روزانه عالی است", []))
        self.set_providers(ScriptedProvider("p", [same]))
        self.service.generate(a)
        self.assertEqual(self.service.generate(b).state, "caption_ready")

    def test_history_survives_content_removal_and_restart(self):
        a, b = self.add_images(2)
        same = caps_json(("کیف چرمی زیبا برای استفاده روزانه عالی است", []))
        other = caps_json(("متنی کاملاً متفاوت و تازه برای محصول دیگر", []))
        self.set_providers(ScriptedProvider("p", [same]))
        self.service.generate(a)
        self.repo.remove(a)                       # content deleted from queue
        self.assertEqual(len(self.caps.recent_bodies()), 1)
        self.db.close()
        self.open()                               # app restart
        self.set_providers(ScriptedProvider("p", [same, other]))
        self.service.generate(b)
        self.assertEqual(self.provider.calls, 2)  # first answer rejected as repeat of old caption


class AvailabilityTests(ServiceCase):
    def test_offline_keeps_content_pending_and_never_fakes_a_caption(self):
        (cid,) = self.add_images(1)
        self.set_providers(ScriptedProvider("p", [NetworkError("آفلاین"), GOOD]))
        out = self.service.generate(cid)
        self.assertEqual(out.state, "waiting")
        self.assertIsNotNone(out.retry_at)
        c = self.repo.get(cid)
        self.assertEqual(c.status, "pending")
        self.assertTrue(c.error_message)
        self.assertEqual(self.caps.for_content(cid), [])
        # still offline-cooldown: no new request is made
        self.assertEqual(self.service.generate(cid).state, "waiting")
        self.assertEqual(self.provider.calls, 1)
        # connection back after the cooldown
        self.clock.advance(31)
        self.assertEqual(self.service.generate(cid).state, "caption_ready")

    def test_process_pending_stops_at_first_waiting_and_resumes(self):
        ids = self.add_images(3)
        self.set_providers(ScriptedProvider("p", [NetworkError("off")]))
        s = self.service.process_pending()
        self.assertTrue(s.waiting)
        self.assertEqual((s.processed, self.provider.calls), (1, 1))
        distinct = [caps_json((f"کپشن شماره {w} با واژه‌های متفاوت", [])) for w in ("یکم نخست", "دوم میانی", "سوم پایانی")]
        self.provider.script = distinct
        self.clock.advance(31)
        s = self.service.process_pending()
        self.assertEqual((s.processed, s.ready, s.waiting), (3, 3, False))
        self.assertTrue(all(self.repo.get(i).status == "caption_ready" for i in ids))

    def test_process_pending_limit_and_skips_disabled(self):
        ids = self.add_images(3)
        self.repo.set_enabled(ids[0], False)
        words = ["نخست", "میانه", "پایان"]
        self.set_providers(ScriptedProvider("p", [caps_json((f"{w} متن جداگانه برای عکس", [])) for w in words]))
        s = self.service.process_pending(limit=1)
        self.assertEqual(s.processed, 1)
        self.assertEqual(self.repo.get(ids[0]).status, "pending")
        self.assertEqual(self.repo.get(ids[1]).status, "caption_ready")

    def test_quota_exhausted_falls_back_to_local_provider(self):
        from autopublisher_core.ai.errors import QuotaExceeded
        (cid,) = self.add_images(1)
        online = ScriptedProvider("gemini", [QuotaExceeded("تمام", retry_after=60)])
        local = ScriptedProvider("ollama", [GOOD], kind="local")
        self.set_providers(online, local)
        self.service.generate(cid)
        self.assertEqual(self.caps.selected_for_content(cid).provider, "ollama")

    def test_content_rejected_goes_to_review(self):
        (cid,) = self.add_images(1)
        self.set_providers(ScriptedProvider("p", [ContentRejected("فیلتر ایمنی")]))
        self.assertEqual(self.service.generate(cid).state, "needs_review")
        self.assertEqual(self.repo.get(cid).status, "needs_review")

    def test_missing_file_never_calls_provider(self):
        (cid,) = self.add_images(1)
        os.remove(self.repo.get(cid).file_path)
        self.set_providers(ScriptedProvider("p", [GOOD]))
        self.assertEqual(self.service.generate(cid).state, "needs_review")
        self.assertEqual(self.provider.calls, 0)

    def test_published_content_is_skipped(self):
        (cid,) = self.add_images(1)
        self.repo.set_status(cid, "published")
        self.set_providers(ScriptedProvider("p", [GOOD]))
        self.assertEqual(self.service.generate(cid).state, "skipped")
        self.assertEqual(self.provider.calls, 0)

    def test_unknown_content_raises(self):
        with self.assertRaises(KeyError):
            self.service.generate("nope")


class VideoAndProfileTests(ServiceCase):
    def test_video_sends_several_frames(self):
        if not make_video(self.media_dir / "v.mp4"):
            self.skipTest("ffmpeg not available")
        self.scanner.scan(self.media_dir)
        cid = self.repo.list()[0].id
        self.set_providers(ScriptedProvider("p", [GOOD]))
        self.assertEqual(self.service.generate(cid).state, "caption_ready")
        self.assertGreaterEqual(len(self.provider.last_images), 1)
        self.assertIn("ویدئو", self.provider.prompts[0])

    def test_video_without_ffmpeg_needs_review(self):
        from unittest import mock
        if not make_video(self.media_dir / "v.mp4"):
            self.skipTest("ffmpeg not available")
        self.scanner.scan(self.media_dir)
        cid = self.repo.list()[0].id
        self.set_providers(ScriptedProvider("p", [GOOD]))
        with mock.patch("autopublisher_core.media.shutil.which", return_value=None):
            out = self.service.generate(cid)
        self.assertEqual(out.state, "needs_review")
        self.assertIn("ffmpeg", out.message)
        self.assertEqual(self.provider.calls, 0)

    def test_per_folder_profiles(self):
        d2 = self.tmp / "other"
        make_image(self.media_dir / "a.jpg", (1, 2, 3))
        make_image(d2 / "b.jpg", (9, 8, 7))
        self.scanner.scan(self.media_dir)
        self.scanner.scan(d2)
        f1, f2 = [r["id"] for r in self.repo.list_folders()]
        p1 = self.caps.create_profile("فروشگاهی", CaptionProfile(brand_name="برند فروشگاه"))
        p2 = self.caps.create_profile("آموزشی", CaptionProfile(brand_name="آکادمی", cta_buy=False))
        self.caps.set_folder_profile(f1, p1)
        self.caps.set_folder_profile(f2, p2)
        by_folder = {c.folder_id: c.id for c in self.repo.list()}
        self.set_providers(ScriptedProvider("p", [caps_json(("متن اول", [])), caps_json(("نوشته‌ای کاملاً دیگر", []))]))
        self.service.generate(by_folder[f1])
        self.service.generate(by_folder[f2])
        self.assertIn("برند فروشگاه", self.provider.prompts[0])
        self.assertIn("آکادمی", self.provider.prompts[1])
        self.assertNotIn("آکادمی", self.provider.prompts[0])
        self.assertEqual(self.caps.for_content(by_folder[f1])[0].profile_id, p1)

    def test_default_profile_created_and_protected(self):
        pid, name, prof = self.caps.ensure_default()
        self.assertEqual(prof, CaptionProfile())
        self.assertEqual(self.caps.ensure_default()[0], pid)
        with self.assertRaises(ValueError):
            self.caps.delete_profile(pid)
        other = self.caps.create_profile("x")
        self.caps.delete_profile(other)
        self.assertEqual(len(self.caps.list_profiles()), 1)

    def test_deleting_profile_falls_back_to_default(self):
        (cid,) = self.add_images(1)
        p = self.caps.create_profile("tmp", CaptionProfile(brand_name="موقت"))
        fid = self.repo.get(cid).folder_id
        self.caps.set_folder_profile(fid, p)
        self.caps.delete_profile(p)
        self.assertEqual(self.caps.profile_for_folder(fid)[1], "پیش‌فرض")


if __name__ == "__main__":
    unittest.main()
