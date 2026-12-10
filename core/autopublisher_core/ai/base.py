"""Provider interface. A new AI service only needs to implement AIProvider."""
from __future__ import annotations

from abc import ABC, abstractmethod
from dataclasses import dataclass


@dataclass
class Availability:
    ok: bool
    reason: str = ""


@dataclass
class GenerationOutput:
    text: str
    model: str


class AIProvider(ABC):
    name: str = ""
    kind: str = "online"        # "online" (free quota applies) or "local"
    rpm_limit: int | None = None  # optional self-imposed pacing limits
    rpd_limit: int | None = None

    @abstractmethod
    def is_available(self) -> Availability:
        """Cheap readiness check. Must NOT consume free-tier quota."""

    @abstractmethod
    def generate(self, prompt: str, images: list[bytes], system: str | None = None) -> GenerationOutput:
        """Call the real service. Raise errors from .errors on failure."""

    # quota day boundaries (UTC by default; providers override with their real reset time)
    def day_start(self, now: float) -> float:
        return now - (now % 86400)

    def next_day_start(self, now: float) -> float:
        return self.day_start(now) + 86400
