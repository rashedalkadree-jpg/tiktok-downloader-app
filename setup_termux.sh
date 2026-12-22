#!/data/data/com.termux/files/usr/bin/bash
set -e

echo "=== تجهيز بيئة Termux لمحمّل تيك توك ==="
pkg update -y
pkg install -y python ffmpeg
pip install --upgrade pip
pip install -r requirements.txt

echo ""
echo "=== منح صلاحية الوصول لمجلد التنزيلات ==="
if command -v termux-setup-storage >/dev/null 2>&1; then
  termux-setup-storage || true
fi

echo ""
echo "تم التجهيز بنجاح! لتشغيل البرنامج اكتب:"
echo "python termux_cli.py"
