"""Deterministic enforcement of profile rules on AI output.

The AI only writes the body. Contact details, fixed hashtags and required phrases
are inserted by code so they can never be invented or altered by the model.
"""
from __future__ import annotations

import re
from dataclasses import dataclass, field

from . import text as T
from .profiles import CaptionProfile

_CURRENCY = r"(?:تومان|تومن|ریال|هزار|میلیون|\$|دلار|درصد|%)"
_PRICE_LIKE = re.compile(rf"(\d[\d,٬.]*)\s*{_CURRENCY}|{_CURRENCY}\s*(\d[\d,٬.]*)")


@dataclass
class Composed:
    text: str
    body: str
    violations: list[str] = field(default_factory=list)


def _digits_only(s: str) -> str:
    return re.sub(r"\D", "", T.to_ascii_digits(s))


def find_violations(profile: CaptionProfile, body: str) -> list[str]:
    v: list[str] = []
    nb = T.normalize(body)
    for w in profile.banned_words:
        nw = T.normalize(w)
        if nw and nw in nb:
            v.append(f"شامل کلمه ممنوع «{w}»")
    allowed_url = T.normalize(profile.store_link)
    for u in T.find_urls(body):
        if not allowed_url or T.normalize(u) not in allowed_url:
            v.append("شامل لینک ساختگی")
            break
    allowed_digits = {_digits_only(profile.phone)} - {""}
    for run in re.findall(r"[\d۰-۹٠-٩][\d۰-۹٠-٩\s\-]{6,}[\d۰-۹٠-٩]", body):
        if _digits_only(run) not in allowed_digits:
            v.append("شامل شماره تماس ساختگی")
            break
    facts = T.normalize(profile.extra_rules + " " + profile.brand_name)
    for m in _PRICE_LIKE.finditer(T.to_ascii_digits(body)):
        num = m.group(1) or m.group(2)
        if _digits_only(num) and _digits_only(num) not in re.sub(r"\D", "", T.to_ascii_digits(facts)):
            v.append("شامل قیمت/درصد/عدد تجاری که کاربر ارائه نکرده")
            break
    return v


def compose(profile: CaptionProfile, body: str, ai_tags: list[str]) -> Composed:
    body, inline_tags = T.extract_hashtags(body.strip())
    if profile.emoji == "none":
        body = T.strip_emoji(body)
    body = re.sub(r"\n{3,}", "\n\n", body).strip()
    violations = find_violations(profile, body)
    ai_body = body  # AI-written part only: used for repetition checks

    nb = T.normalize(body)
    for phrase in profile.required_phrases:
        if phrase.strip() and T.normalize(phrase) not in nb:
            body = f"{body}\n{phrase.strip()}"
            nb = T.normalize(body)

    parts = [body]
    if profile.append_contact_info:
        lines = []
        if profile.phone:
            lines.append(f"تماس: {profile.phone}")
        if profile.address:
            lines.append(f"آدرس: {profile.address}")
        if profile.store_link:
            lines.append(f"فروشگاه: {profile.store_link}")
        if lines:
            parts.append("\n".join(lines))

    tags: list[str] = []
    seen: set[str] = set()
    for t in [T.normalize_hashtag(x) for x in profile.fixed_hashtags] + \
             [T.normalize_hashtag(x) for x in (ai_tags + inline_tags)]:
        if t and t.lower() not in seen:
            seen.add(t.lower())
            tags.append(t)
    fixed_n = len([x for x in profile.fixed_hashtags if T.normalize_hashtag(x)])
    tags = tags[:max(profile.hashtag_count, fixed_n)]
    if tags:
        parts.append(" ".join(tags))

    final = "\n\n".join(p for p in parts if p)
    if len(final) > profile.max_chars:
        violations.append(f"طول کپشن ({len(final)}) از سقف {profile.max_chars} بیشتر است")
    return Composed(final, ai_body, violations)
