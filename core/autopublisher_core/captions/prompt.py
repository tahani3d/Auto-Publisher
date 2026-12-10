"""Prompt construction and response parsing (Persian)."""
from __future__ import annotations

import json
import re

from . import text as T
from .profiles import CaptionProfile

SYSTEM = (
    "تو یک کپشن‌نویس حرفه‌ای فارسی برای شبکه‌های اجتماعی هستی. "
    "فقط چیزی را بنویس که واقعاً در تصویر دیده می‌شود یا کاربر صراحتاً ارائه کرده است. "
    "هرگز قیمت، جنس، اندازه، مشخصات فنی، تخفیف، شماره تلفن، آدرس یا لینک نساز. "
    "خروجی باید فقط JSON معتبر باشد."
)

_LENGTH = {"short": "کوتاه (حدود ۸۰ تا ۱۵۰ نویسه)", "medium": "متوسط (حدود ۱۵۰ تا ۳۵۰ نویسه)",
           "long": "بلند (حدود ۳۵۰ تا ۷۰۰ نویسه)"}
_EMOJI = {"none": "هیچ ایموجی استفاده نکن", "low": "حداکثر ۱ تا ۲ ایموجی",
          "medium": "۳ تا ۵ ایموجی مرتبط و متعادل", "high": "ایموجی فراوان و پرانرژی"}
_PROMO = {0: "غیرتبلیغاتی و اطلاع‌رسانی", 1: "کمی تبلیغاتی", 2: "تبلیغاتی", 3: "بسیار تبلیغاتی و ترغیب‌کننده"}


def build_prompt(profile: CaptionProfile, *, is_video: bool, suggestions: int,
                 avoid_openings: list[str], feedback: list[str] | None = None) -> str:
    fixed_n = len([t for t in profile.fixed_hashtags if t.strip()])
    ai_tags = max(0, profile.hashtag_count - fixed_n)
    L = [
        f"{'این فریم‌ها از یک ویدئو هستند' if is_video else 'این تصویر است'}. ابتدا محتوای بصری را با دقت بررسی کن، سپس کپشن بنویس.",
        f"لحن: {profile.tone}؛ {'رسمی' if profile.formality == 'formal' else 'صمیمی'}.",
        f"طول: {_LENGTH[profile.length]}.",
        f"ایموجی: {_EMOJI[profile.emoji]}.",
        f"میزان تبلیغاتی بودن: {_PROMO[profile.promo_level]}.",
        "در انتها دعوت به خرید یا سفارش داشته باش." if profile.cta_buy else "دعوت به خرید ننویس.",
        "یک دعوت به تعامل (نظر دادن، ذخیره، اشتراک‌گذاری) اضافه کن." if profile.cta_engage else "",
        f"نام برند: {profile.brand_name} (در صورت مناسب بودن طبیعی ذکر شود)." if profile.brand_name else "",
        f"کلمات ممنوع (هرگز استفاده نکن): {'، '.join(profile.banned_words)}." if profile.banned_words else "",
        f"اطلاعات و قوانین ارائه‌شده توسط کاربر (تنها منبع مجاز برای مشخصات محصول): {profile.extra_rules}"
        if profile.extra_rules else "کاربر هیچ مشخصات محصولی ارائه نکرده؛ پس فقط از روی تصویر بنویس.",
        "شماره تماس، آدرس و لینک را در متن ننویس؛ برنامه خودش اضافه می‌کند.",
        f"{ai_tags} هشتگ فارسی مرتبط جداگانه در فیلد hashtags بده (بدون علامت #)." if ai_tags else "هشتگ نده (hashtags را خالی بگذار).",
    ]
    if avoid_openings:
        L.append("کپشن نباید شبیه این شروع‌ها یا ساختارهای قبلی باشد: " + " | ".join(avoid_openings))
    if feedback:
        L.append("مشکلات تلاش قبلی که باید رفع شود: " + "؛ ".join(feedback))
    L.append(f'دقیقاً {suggestions} پیشنهاد متفاوت بده. فقط این JSON را برگردان: '
             '{"captions":[{"text":"متن کپشن بدون هشتگ","hashtags":["برچسب۱","برچسب۲"]}]}')
    return "\n".join(x for x in L if x)


def parse_response(raw: str) -> list[tuple[str, list[str]]]:
    """Return [(body, hashtags)]. Tolerates code fences, bare lists and plain text."""
    s = raw.strip()
    s = re.sub(r"^```(?:json)?\s*|\s*```$", "", s, flags=re.I).strip()
    try:
        data = json.loads(s)
    except json.JSONDecodeError:
        m = re.search(r"\{.*\}", s, re.S)
        data = None
        if m:
            try:
                data = json.loads(m.group(0))
            except json.JSONDecodeError:
                data = None
    items = None
    if isinstance(data, dict):
        items = data.get("captions") or data.get("suggestions")
        if items is None and "text" in data:
            items = [data]
    elif isinstance(data, list):
        items = data
    out: list[tuple[str, list[str]]] = []
    if isinstance(items, list):
        for it in items:
            if isinstance(it, str) and it.strip():
                out.append((it.strip(), []))
            elif isinstance(it, dict):
                t = str(it.get("text") or it.get("caption") or "").strip()
                tags = [str(x) for x in (it.get("hashtags") or []) if str(x).strip()]
                if t:
                    out.append((t, tags))
    elif s and data is None:
        out.append((s, []))  # plain-text fallback
    return out


def opening(body: str, words: int = 6) -> str:
    return " ".join(T.tokens(body)[:words])
