"""Provider error hierarchy. user_message is Persian and safe to show in the UI;
technical holds details for the error log (never put API keys in either)."""
from __future__ import annotations


class ProviderError(Exception):
    default_message = "خطای ارائه‌دهنده هوش مصنوعی"

    def __init__(self, technical: str = "", user_message: str | None = None):
        super().__init__(technical or self.default_message)
        self.technical = technical
        self.user_message = user_message or self.default_message


class QuotaExceeded(ProviderError):
    """Free quota / rate limit hit. daily=True means retry only after the daily reset."""
    default_message = "سهمیه رایگان این سرویس تمام شده است"

    def __init__(self, technical: str = "", retry_after: float | None = None, daily: bool = False,
                 user_message: str | None = None):
        super().__init__(technical, user_message)
        self.retry_after = retry_after
        self.daily = daily


class NetworkError(ProviderError):
    default_message = "اتصال به سرویس برقرار نشد (اینترنت یا سرویس محلی در دسترس نیست)"


class TemporaryError(ProviderError):
    default_message = "سرویس موقتاً در دسترس نیست یا شلوغ است"


class AuthError(ProviderError):
    default_message = "کلید API تنظیم نشده یا نامعتبر است"


class ConfigError(ProviderError):
    default_message = "تنظیمات ارائه‌دهنده نادرست است"


class ContentRejected(ProviderError):
    """The service refused this specific image/request. Not the provider's fault."""
    default_message = "سرویس هوش مصنوعی این تصویر را نپذیرفت"


class NoProviderAvailable(ProviderError):
    default_message = "هیچ سرویس هوش مصنوعی در دسترس نیست"

    def __init__(self, user_message: str = "", technical: str = "", retry_at: float | None = None,
                 reasons: dict | None = None):
        super().__init__(technical, user_message or None)
        self.retry_at = retry_at
        self.reasons = reasons or {}
