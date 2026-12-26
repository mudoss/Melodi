#!/usr/bin/env bash
set -e
cd "$(dirname "$0")"

if ! command -v python3 >/dev/null 2>&1; then
  echo "Python 3 bulunamadı. https://www.python.org/downloads/ adresinden kur."
  exit 1
fi

if [ ! -x ".venv/bin/python" ]; then
  echo "İlk kurulum yapılıyor, birkaç dakika sürebilir..."
  python3 -m venv .venv
fi

.venv/bin/python -m pip install --quiet --upgrade pip

if ! .venv/bin/python -m pip install --quiet -r requirements.txt; then
  echo "Kurulum başarısız oldu. .venv klasörünü silip tekrar dene."
  exit 1
fi

if ! .venv/bin/python -c "from PySide6.QtWidgets import QApplication; import spotdl" >/dev/null 2>&1; then
  echo "Kurulum tamamlanmadı. .venv klasörünü silip tekrar dene."
  exit 1
fi

exec .venv/bin/python app.py
