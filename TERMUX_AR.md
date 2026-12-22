# تشغيل محمّل تيك توك على أندرويد (Termux)

## 1. تثبيت Termux
- حمّل تطبيق **Termux** من **F-Droid** (لا تستخدم نسخة متجر Google Play لأنها قديمة ولا تعمل التحديثات فيها بشكل صحيح).

## 2. تثبيت الأدوات المطلوبة داخل Termux
افتح تطبيق Termux والصق الأمر التالي ثم اضغط Enter:

```bash
pkg update -y && pkg install -y python ffmpeg && pip install yt-dlp
```

ثم امنح التطبيق صلاحية حفظ الملفات في ذاكرة الهاتف (ستظهر نافذة موافقة، اضغط **سماح / Allow**):

```bash
termux-setup-storage
```

## 3. تشغيل البرنامج

### الطريقة السهلة (أمر مباشر بدون ملفات إضافية)
- لتحميل **فيديو واحد** وحفظه مباشرة في مجلد `Download/TikTok`:
  ```bash
  yt-dlp -P ~/storage/downloads/TikTok "رابط_الفيديو_هنا"
  ```
- لتحميل **الصوت فقط (MP3)**:
  ```bash
  yt-dlp -P ~/storage/downloads/TikTok -x --audio-format mp3 "رابط_الفيديو_هنا"
  ```
- لتحميل **عدة روابط دفعة واحدة** (بعد حفظ الروابط في ملف `links.txt` كل رابط في سطر):
  ```bash
  yt-dlp -P ~/storage/downloads/TikTok -a links.txt
  ```

### الطريقة التفاعلية (باستخدام `termux_cli.py`)
إذا نسخت ملفات المشروع (`downloader.py` و `termux_cli.py`) إلى مجلد داخل Termux:
```bash
python termux_cli.py
```
ستظهر لك قائمة بسيطة لتحميل رابط واحد، أو عدة روابط، أو تغيير الجودة / `MP3`، أو تغيير مجلد الحفظ.

> يُرجى احترام حقوق الملكية الفكرية وتحميل الفيديوهات العامة التي لديك إذن بحفظها فقط.
