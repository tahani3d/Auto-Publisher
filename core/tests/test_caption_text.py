import json
import unittest

from autopublisher_core.captions import CaptionProfile
from autopublisher_core.captions import text as T
from autopublisher_core.captions.postprocess import compose, find_violations
from autopublisher_core.captions.prompt import build_prompt, parse_response


class TextTests(unittest.TestCase):
    def test_normalize_unifies_persian_arabic_variants(self):
        self.assertEqual(T.normalize("كتاب يك"), T.normalize("کتاب یک"))
        self.assertEqual(T.normalize("می\u200cخواهم"), "می خواهم")
        self.assertEqual(T.normalize("۱۲۳ ١٢٣"), "123 123")
        self.assertEqual(T.normalize("سلام ✨!"), "سلام")

    def test_similarity(self):
        a = "این کیف چرمی دست‌دوز برای استفاده روزانه عالی است"
        self.assertGreater(T.similarity(a, a), 0.95)
        self.assertLess(T.similarity(a, "امروز هوا آفتابی است و پارک شلوغ شده"), 0.2)
        # same opening words => treated as repetition even if the rest differs
        self.assertGreaterEqual(T.similarity("سلام دوستان عزیز امروز کیف", "سلام دوستان عزیز فردا کفش"), 0.9)

    def test_hashtags(self):
        self.assertEqual(T.normalize_hashtag("#خرید ارزان"), "#خرید_ارزان")
        self.assertEqual(T.normalize_hashtag("  "), "")
        body, tags = T.extract_hashtags("متن زیبا #تست #دوم_من پایان")
        self.assertEqual(tags, ["#تست", "#دوم_من"])
        self.assertNotIn("#", body)


class ProfileTests(unittest.TestCase):
    def test_defaults_match_spec(self):
        p = CaptionProfile()
        self.assertEqual((p.tone, p.length, p.emoji, p.hashtag_count, p.cta_buy, p.avoid_repetition),
                         ("تبلیغاتی و صمیمی", "medium", "medium", 5, True, True))

    def test_validation_and_json_roundtrip(self):
        p = CaptionProfile(banned_words=["ارزان"], fixed_hashtags=["#فروشگاه"], brand_name="برند")
        self.assertEqual(CaptionProfile.from_json(p.to_json()), p)
        for bad in (dict(length="x"), dict(emoji="x"), dict(hashtag_count=31), dict(promo_level=9),
                    dict(max_chars=10), dict(formality="x")):
            with self.assertRaises(ValueError):
                CaptionProfile(**bad).validate()


class ComposeTests(unittest.TestCase):
    def test_emoji_none_strips_emoji(self):
        c = compose(CaptionProfile(emoji="none"), "سلام ✨ دنیا 😍", [])
        self.assertNotIn("✨", c.text)
        self.assertNotIn("😍", c.text)

    def test_emoji_kept_when_allowed(self):
        self.assertIn("✨", compose(CaptionProfile(emoji="medium"), "سلام ✨", []).text)

    def test_banned_word_detected_with_normalization(self):
        p = CaptionProfile(banned_words=["ارزان"])
        self.assertTrue(compose(p, "بهترین و ارزان‌ترین", []).violations)
        self.assertFalse(compose(p, "بهترین کیفیت", []).violations)

    def test_required_phrase_appended_once_and_excluded_from_ai_body(self):
        p = CaptionProfile(required_phrases=["ارسال به سراسر کشور"])
        c = compose(p, "کیف زیبا", [])
        self.assertEqual(c.text.count("ارسال به سراسر کشور"), 1)
        self.assertEqual(c.body, "کیف زیبا")
        c2 = compose(p, "کیف زیبا؛ ارسال به سراسر کشور", [])
        self.assertEqual(c2.text.count("ارسال به سراسر کشور"), 1)

    def test_contact_info_added_by_code(self):
        p = CaptionProfile(phone="09121234567", address="تهران، خیابان آزادی", store_link="https://shop.ir/x")
        t = compose(p, "کیف", []).text
        for s in ("09121234567", "تهران، خیابان آزادی", "https://shop.ir/x"):
            self.assertIn(s, t)
        t2 = compose(CaptionProfile(phone="0912", append_contact_info=False), "کیف", []).text
        self.assertNotIn("0912", t2)

    def test_hashtag_count_fixed_first_dedupe(self):
        p = CaptionProfile(hashtag_count=3, fixed_hashtags=["#فروشگاه_من"])
        t = compose(p, "متن #سوم", ["اول", "فروشگاه من", "دوم", "چهارم"]).text
        tags = t.splitlines()[-1].split()
        self.assertEqual(len(tags), 3)
        self.assertEqual(tags[0], "#فروشگاه_من")
        self.assertEqual(len(set(tags)), 3)

    def test_zero_hashtags(self):
        t = compose(CaptionProfile(hashtag_count=0), "متن", ["الف", "ب"]).text
        self.assertNotIn("#", t)

    def test_fixed_hashtags_never_dropped(self):
        p = CaptionProfile(hashtag_count=1, fixed_hashtags=["#الف", "#ب"])
        self.assertEqual(len(compose(p, "x", ["ج"]).text.splitlines()[-1].split()), 2)

    def test_too_long_is_a_violation(self):
        p = CaptionProfile(max_chars=50)
        self.assertTrue(any("طول" in v for v in compose(p, "الف " * 40, []).violations))

    def test_invented_contact_and_price_detected(self):
        p = CaptionProfile(phone="09121234567", store_link="https://shop.ir")
        self.assertTrue(find_violations(p, "تماس بگیرید ۰۹۳۵۱۱۱۲۲۳۳"))
        self.assertFalse(find_violations(p, "تماس بگیرید ۰۹۱۲۱۲۳۴۵۶۷"))
        self.assertTrue(find_violations(p, "سایت ما https://fake.com"))
        self.assertFalse(find_violations(p, "سایت ما https://shop.ir"))
        self.assertTrue(find_violations(p, "فقط ۲۵۰ هزار تومان"))
        self.assertTrue(find_violations(p, "تخفیف ۳۰ درصد"))
        ok = CaptionProfile(extra_rules="قیمت: 250 هزار تومان")
        self.assertFalse(find_violations(ok, "فقط ۲۵۰ هزار تومان"))
        self.assertFalse(find_violations(p, "یک کیف چرمی زیبا"))


class PromptTests(unittest.TestCase):
    def test_prompt_contains_rules(self):
        p = CaptionProfile(banned_words=["ارزان"], brand_name="برند الف", extra_rules="جنس: چرم طبیعی",
                           fixed_hashtags=["#الف"], hashtag_count=4, emoji="none", cta_engage=True)
        s = build_prompt(p, is_video=False, suggestions=2, avoid_openings=["سلام دوستان"], feedback=["مشکل X"])
        for needle in ("ارزان", "برند الف", "جنس: چرم طبیعی", "3 هشتگ", "هیچ ایموجی", "سلام دوستان",
                       "مشکل X", "دقیقاً 2", "تعامل"):
            self.assertIn(needle, s)
        self.assertIn("هیچ مشخصات محصولی ارائه نکرده", build_prompt(CaptionProfile(), is_video=True, suggestions=1,
                                                                    avoid_openings=[]))

    def test_parse_variants(self):
        j = json.dumps({"captions": [{"text": "الف", "hashtags": ["ب"]}, {"text": "ج"}]}, ensure_ascii=False)
        self.assertEqual(parse_response(j), [("الف", ["ب"]), ("ج", [])])
        self.assertEqual(parse_response("```json\n" + j + "\n```"), [("الف", ["ب"]), ("ج", [])])
        self.assertEqual(parse_response('["الف","ب"]'), [("الف", []), ("ب", [])])
        self.assertEqual(parse_response('{"text":"تک"}'), [("تک", [])])
        self.assertEqual(parse_response("متن ساده بدون json"), [("متن ساده بدون json", [])])
        self.assertEqual(parse_response('{"captions": []}'), [])
        self.assertEqual(parse_response("پیش از آن {\"captions\":[{\"text\":\"ز\"}]} پس از آن"), [("ز", [])])


if __name__ == "__main__":
    unittest.main()
