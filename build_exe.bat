@echo off
chcp 65001 >nul
cd /d "%~dp0"

where python >nul 2>nul
if errorlevel 1 (
  echo Python bulunamadi. https://www.python.org/downloads/ adresinden kur.
  echo Kurulumda "Add python.exe to PATH" secenegini isaretle.
  pause
  exit /b 1
)

if not exist ".venv\Scripts\python.exe" (
  echo Ilk kurulum yapiliyor, birkac dakika surebilir...
  python -m venv .venv
)

".venv\Scripts\python.exe" -m pip install --quiet --upgrade pip
".venv\Scripts\python.exe" -m pip install --quiet -r requirements.txt
if errorlevel 1 (
  echo Paketler kurulamadi. Internet baglantisini kontrol et.
  pause
  exit /b 1
)

".venv\Scripts\python.exe" -m pip install --quiet pyinstaller
if errorlevel 1 (
  echo PyInstaller kurulamadi. Internet baglantisini kontrol et.
  pause
  exit /b 1
)

echo.
echo 1/3  Uygulama derleniyor, bu 3-10 dakika surebilir. Pencereyi kapatma...
echo.

".venv\Scripts\python.exe" -m PyInstaller --noconfirm --clean --onedir --windowed --name MelodiCore ^
  --icon "icon.ico" ^
  --add-data "icon.ico;." ^
  --add-data "icon.png;." ^
  --collect-all spotdl ^
  --collect-all spotipyfree ^
  --collect-all spotipy ^
  --collect-all yt_dlp ^
  --collect-all ytmusicapi ^
  --collect-all syncedlyrics ^
  --collect-all soundcloud_v2 ^
  --collect-all datastar_py ^
  --collect-all pykakasi ^
  --copy-metadata spotdl ^
  --copy-metadata spotipyfree ^
  --copy-metadata yt-dlp ^
  --copy-metadata syncedlyrics ^
  app.py

if errorlevel 1 (
  echo.
  echo Derleme basarisiz. Yukaridaki hata mesajini bana gonder.
  pause
  exit /b 1
)

echo.
echo 2/3  Dosyalar tek pakete konuyor...
echo.

if exist "payload.zip" del /q "payload.zip"

".venv\Scripts\python.exe" build_payload.py "dist\MelodiCore" "payload.zip"
if errorlevel 1 (
  echo Paket olusturulamadi.
  pause
  exit /b 1
)

echo.
echo 3/3  Tek dosya olusturuluyor...
echo.

".venv\Scripts\python.exe" -m PyInstaller --noconfirm --clean --onefile --windowed --name Melodi ^
  --icon "icon.ico" ^
  --add-data "payload.zip;." ^
  launcher.py

if errorlevel 1 (
  echo Tek dosya olusturulamadi. Yukaridaki hata mesajini bana gonder.
  pause
  exit /b 1
)

echo.
echo Hazir: dist\Melodi.exe
echo Bu tek dosyayi istedigin yere kopyalayip cift tikla.
echo Ilk acilis dosyalari hazirladigi icin biraz uzun surer, sonraki acilislar hizlidir.
start "" "dist"
pause
