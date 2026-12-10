"""Persian-aware text normalization and repetition detection."""
from __future__ import annotations

import re

_DIACRITICS = re.compile("[\u064B-\u065F\u0670\u0640]")
_EMOJI = re.compile("[\U0001F000-\U0001FAFF\u2600-\u27BF\u2B00-\u2BFF\uFE0F\u200D\u20E3]")
_URL = re.compile(r"(https?://\S+|www\.\S+|\b[\w-]+\.(?:com|ir|org|net|me|co)\b\S*)", re.I)
_DIGITS = str.maketrans("۰۱۲۳۴۵۶۷۸۹٠١٢٣٤٥٦٧٨٩", "01234567890123456789")


def to_ascii_digits(s: str) -> str:
    return s.translate(_DIGITS)


def strip_emoji(s: str) -> str:
    return re.sub(r"[ \t]{2,}", " ", _EMOJI.sub("", s)).strip()


def normalize(s: str) -> str:
    s = s.replace("ي", "ی").replace("ك", "ک").replace("ة", "ه").replace("ۀ", "ه")
    s = _DIACRITICS.sub("", s)
    s = s.replace("\u200c", " ")
    s = to_ascii_digits(s).lower()
    s = _EMOJI.sub(" ", s)
    s = re.sub(r"[^\w\s]|_", " ", s)
    return re.sub(r"\s+", " ", s).strip()


def tokens(s: str) -> list[str]:
    n = normalize(s)
    return n.split() if n else []


def _jaccard(a: set, b: set) -> float:
    if not a and not b:
        return 1.0
    return len(a & b) / len(a | b) if (a | b) else 0.0


def similarity(a: str, b: str, opening_words: int = 3) -> float:
    """0..1. Mix of word and word-pair overlap; identical openings count as similar."""
    ta, tb = tokens(a), tokens(b)
    if not ta or not tb:
        return 0.0
    uni = _jaccard(set(ta), set(tb))
    bi = _jaccard(set(zip(ta, ta[1:])), set(zip(tb, tb[1:])))
    score = 0.5 * uni + 0.5 * bi
    if len(ta) >= opening_words and len(tb) >= opening_words and ta[:opening_words] == tb[:opening_words]:
        score = max(score, 0.99)  # identical opening -> treated as repetition
    return score


def max_similarity(text: str, history: list[str]) -> float:
    return max((similarity(text, h) for h in history), default=0.0)


def normalize_hashtag(tag: str) -> str:
    t = tag.strip().lstrip("#＃").strip()
    t = re.sub(r"\s+", "_", t)
    t = re.sub(r"[^\w]", "", t, flags=re.UNICODE)
    return f"#{t}" if t else ""


def extract_hashtags(s: str) -> tuple[str, list[str]]:
    """Return (text without hashtags, hashtags)."""
    tags = [normalize_hashtag(m) for m in re.findall(r"[#＃][\w\u200c]+", s)]
    body = re.sub(r"[#＃][\w\u200c]+", "", s)
    body = re.sub(r"[ \t]+\n", "\n", body)
    body = re.sub(r"[ \t]{2,}", " ", body)
    return body.strip(), [t for t in tags if t]


def find_urls(s: str) -> list[str]:
    return _URL.findall(s)
