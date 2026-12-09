# AutoPublisher (مرحله ۱: هسته و مدیریت محتوا)

نرم‌افزار انتشار خودکار تصویر/ویدئو در شبکه‌های اجتماعی با کپشن هوش مصنوعی **رایگان**.

## وضعیت فعلی
فقط مرحله ۱ انجام شده است: پایگاه داده SQLite با مهاجرت نسخه‌ای، اسکن پوشه، شناسایی تصویر/ویدئو،
مرتب‌سازی، جلوگیری از ثبت تکراری، پیش‌نمایش و کنترل صف (حذف/جابه‌جایی/غیرفعال‌سازی).
**هنوز پیاده‌سازی نشده:** هوش مصنوعی، زمان‌بندی، اتصال شبکه‌های اجتماعی، رابط ویندوز و اندروید، ساخت APK/EXE.

## ساختار
```
core/autopublisher_core/   منطق مستقل از رابط (database, migrations, media, scanner, repository, preview)
core/tests/                تست‌ها (unittest)
android/  windows/         مراحل ۷ و ۶
.github/workflows/         core-tests.yml (workflow های APK/EXE در مراحل بعد)
```

## اجرای تست‌ها
```
pip install -r requirements.txt
PYTHONPATH=core:core/tests python -m unittest discover -s core/tests -v
```
پیش‌نمایش ویدئو به ffmpeg روی PATH نیاز دارد؛ بدون آن، پیش‌نمایش ساخته نمی‌شود (None) و رابط باید جایگزین نشان دهد.

## نمونه استفاده
```python
from autopublisher_core import Database, ContentRepository, FolderScanner
repo = ContentRepository(Database("autopublisher.db"))
result = FolderScanner(repo).scan("/path/to/photos")
print(len(result.new), "جدید;", len(result.duplicates), "تکراری")
```

## رفتار تکراری‌ها
تکراری بودن بر اساس مسیر **و** هش SHA-256 محتوا تشخیص داده می‌شود. فایل هم‌محتوا با مسیر دیگر: اگر فایل قبلی
هنوز هست «تکراری» (ثبت نمی‌شود)، اگر نیست «جابه‌جاشده» (مسیر به‌روز می‌شود).
