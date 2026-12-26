@echo off
chcp 65001 >nul
cd /d "%~dp0"

where python >nul 2>nul
if errorlevel 1 (
  echo Python bulunamadi. https://www.python.org/downloads/ adresinden kur
  echo Kurulumda "Add python.exe to PATH" secenegini isaretle.
  pause
  exit /b 1
)

if not exist ".venv\Scripts\python.exe" (
  echo Ilk kurulum yapiliyor, birkac dakika surebilir...
  python -m venv .venv
)

".venv\Scripts\python.exe" -m pip install --quiet --upgrade pip
echo Gerekli paketler kontrol ediliyor, bu bir kac dakika surebilir...

".venv\Scripts\python.exe" -m pip install --quiet -r requirements.txt
if errorlevel 1 (
  echo.
  echo Kurulum basarisiz oldu. Klasor bozuk olabilir; .venv klasorunu silip tekrar dene.
  pause
  exit /b 1
)

"".venv\Scripts\python.exe" -c "from PySide6.QtWidgets import QApplication; import spotdl" >nul 2>nul
if errorlevel 1 (
  echo.
  echo Kurulum tamamlanmadi. .venv klasorunu silip tekrar dene.
  pause
  exit /b 1
)

echo Uygulama aciliyor. Bu pencereyi kapatabilirsin.
start "" ".venv\Scripts\pythonw.exe" app.py

pause
