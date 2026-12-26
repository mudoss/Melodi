"""Melodi tek dosya başlatıcı.

Tek exe'yi istediğin yere taşırsın. İlk açılışta dosyaları önbellek klasörüne
çıkarır, sonraki açılışlar doğrudan oradan başlar. Bu yüzden ilk açılış biraz
uzun, sonraki açılışlar hızlıdır.
"""

from __future__ import annotations

import hashlib
import os
import shutil
import subprocess
import sys
import zipfile
from pathlib import Path

APP_NAME = "Melodi"
INNER_DIR = "MelodiCore"
INNER_EXE = "MelodiCore.exe"
VERSION_MEMBER = "_version.txt"


def base_dir() -> Path:
    """Exe'nin (veya betiğin) bulunduğu klasör."""

    if getattr(sys, "frozen", False):
        return Path(getattr(sys, "_MEIPASS", Path(sys.executable).parent))
    return Path(__file__).resolve().parent


def cache_dir() -> Path:
    """Kalıcı önbellek klasörü."""

    if os.name == "nt":
        root = os.environ.get("LOCALAPPDATA") or str(Path.home() / "AppData" / "Local")
        return Path(root) / APP_NAME
    root = os.environ.get("XDG_DATA_HOME") or str(Path.home() / ".local" / "share")
    return Path(root) / APP_NAME.lower()


def digest(path: Path) -> str:
    """Dosyanın özeti; paket değişti mi anlamak için."""

    sha = hashlib.sha256()
    with path.open("rb") as handle:
        for chunk in iter(lambda: handle.read(1024 * 1024), b""):
            sha.update(chunk)
    return sha.hexdigest()


def payload_version(payload: Path) -> str:
    """Paketin sürüm kimliğini okur.

    Paketin içindeki küçük `_version.txt` dosyası okunur; böylece açılışta
    büyük zip dosyası baştan sona okunmaz. Eski paketlerde bu dosya yoksa
    bir kez tam özet hesaplanır.
    """

    try:
        with zipfile.ZipFile(payload) as archive:
            version = archive.read(VERSION_MEMBER).decode("utf-8", "replace").strip()
        if version:
            return version[:12]
    except (KeyError, OSError, zipfile.BadZipFile):
        pass
    return digest(payload)[:12]


def show_error(message: str) -> None:
    """Konsol yoksa Windows'ta uyarı penceresi gösterir."""

    if os.name == "nt":
        try:
            import ctypes

            ctypes.windll.user32.MessageBoxW(None, message, APP_NAME, 0x10)  # type: ignore[attr-defined]
        except Exception:
            pass
    print(message)


def in_use(folder: Path) -> bool:
    """Klasördeki uygulama şu an çalışıyor mu?

    Windows çalışan exe'yi yazmaya izin vermez; bu yüzden yazma denemesi
    güvenilir bir "açık mı" testidir. Dosyaya bir şey yazılmaz.
    """

    exe = folder / INNER_EXE
    if not exe.exists():
        return False
    try:
        handle = exe.open("ab")
    except OSError:
        return True
    handle.close()
    return False


def cleanup(root: Path, keep: Path) -> None:
    """Eski sürüm klasörlerini siler; açık olan silinemezse bırakır."""

    try:
        entries = list(root.iterdir())
    except OSError:
        return

    for entry in entries:
        if entry == keep or not entry.is_dir():
            continue
        if not entry.name.startswith(INNER_DIR):
            continue
        # Çalışan bir sürümün dosyalarını silme: uygulama yarıda bozulur.
        if in_use(entry):
            continue
        shutil.rmtree(entry, ignore_errors=True)


def prepare(payload: Path, root: Path, exe_name: str = INNER_EXE) -> Path:
    """Paketi sürüme özel klasöre çıkarır ve iç exe yolunu döndürür."""

    if not payload.exists():
        raise FileNotFoundError(f"Paket bulunamadı: {payload}")

    # Her paket kendi klasörüne çıkar: çalışan uygulamanın dosyaları bozulmaz.
    target = root / f"{INNER_DIR}-{payload_version(payload)}"
    inner = target / exe_name

    if not inner.exists():
        root.mkdir(parents=True, exist_ok=True)
        temp = root / f"{target.name}.new"
        shutil.rmtree(temp, ignore_errors=True)
        temp.mkdir(parents=True, exist_ok=True)
        with zipfile.ZipFile(payload) as archive:
            archive.extractall(temp)

        try:
            if target.exists():
                shutil.rmtree(target)
            temp.rename(target)
        except OSError:
            # Hedef silinemezse (açık uygulama) hazır klasörden çalıştır.
            if not inner.exists():
                shutil.rmtree(temp, ignore_errors=True)
                raise

    cleanup(root, target)
    return inner


def main() -> int:
    try:
        payload = base_dir() / "payload.zip"
        data_dir = cache_dir() / "data"
        # Ayarlar ve indirme kayıtları güncellemede silinmesin diye ayrı klasörde tutulur.
        data_dir.mkdir(parents=True, exist_ok=True)
        env = dict(os.environ, MELODI_DATA=str(data_dir))
        exe = prepare(payload, cache_dir())
        subprocess.Popen([str(exe)], cwd=str(exe.parent), env=env, close_fds=True)
    except Exception as exc:  # kullanıcıya anlaşılır tek mesaj
        show_error(f"Melodi başlatılamadı: {exc}")
        return 1
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
