"""Caption profile: every caption setting required by the spec, validated."""
from __future__ import annotations

import json
from dataclasses import asdict, dataclass, field

LENGTHS = ("short", "medium", "long")
EMOJI_LEVELS = ("none", "low", "medium", "high")
FORMALITY = ("friendly", "formal")


@dataclass
class CaptionProfile:
    tone: str = "تبلیغاتی و صمیمی"
    length: str = "medium"
    emoji: str = "medium"
    hashtag_count: int = 5            # total, fixed hashtags included
    promo_level: int = 2              # 0 none .. 3 very promotional
    cta_buy: bool = True
    cta_engage: bool = False
    formality: str = "friendly"
    banned_words: list[str] = field(default_factory=list)
    required_phrases: list[str] = field(default_factory=list)
    fixed_hashtags: list[str] = field(default_factory=list)
    brand_name: str = ""
    phone: str = ""
    address: str = ""
    store_link: str = ""
    extra_rules: str = ""             # also the ONLY place to give product facts (price, material...)
    append_contact_info: bool = True
    max_chars: int = 2000
    avoid_repetition: bool = True
    similarity_threshold: float = 0.55

    def validate(self) -> None:
        if self.length not in LENGTHS:
            raise ValueError(f"length must be one of {LENGTHS}")
        if self.emoji not in EMOJI_LEVELS:
            raise ValueError(f"emoji must be one of {EMOJI_LEVELS}")
        if self.formality not in FORMALITY:
            raise ValueError(f"formality must be one of {FORMALITY}")
        if not 0 <= self.hashtag_count <= 30:
            raise ValueError("hashtag_count must be 0..30")
        if not 0 <= self.promo_level <= 3:
            raise ValueError("promo_level must be 0..3")
        if not 50 <= self.max_chars <= 2200:
            raise ValueError("max_chars must be 50..2200 (Instagram limit is 2200)")
        if not 0.1 <= self.similarity_threshold <= 1.0:
            raise ValueError("similarity_threshold must be 0.1..1.0")

    def to_json(self) -> str:
        return json.dumps(asdict(self), ensure_ascii=False)

    @classmethod
    def from_json(cls, s: str) -> "CaptionProfile":
        d = json.loads(s)
        known = {k: v for k, v in d.items() if k in cls.__dataclass_fields__}
        p = cls(**known)
        p.validate()
        return p
