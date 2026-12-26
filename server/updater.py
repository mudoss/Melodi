"""Uygulama içinden güncelleme: yt-dlp, spotdl, ffmpeg ve Deno.

- yt-dlp ve spotdl PyPI'dan indirilir, denenir ve veri klasörüne yazılır.
- ffmpeg ve Deno her indirme başında zaten en güncel sürüme çekilir;
  bu modül onları da manuel kontrolde tazeler ve sürümlerini gösterir.

Önemli: güncelleme asla uygulamayı bozmaz.
- İndirme/deneme/doğrulama başarısız olursa eski sürüm kalır.
- Yeni sürüm bozuksa bir sonraki açılışta devre dışı bırakılır ve
  gömülü sürüme dönülür.
- Uygulamanın kendisi (arayüz, PySide6) güncellenmez; o hâlâ yeni exe ister.

Kullanım:
    updater.check_all(log)     -> dört aracı kontrol eder, yenisi varsa indirir
    updater.update_status()    -> sürüm bilgisi (arayüz için)
"""

from __future__ import annotations

import hashlib
import importlib
import importlib.metadata
import json
import os
import re
import shutil
import subprocess
import sys
import threading
import zipfile
from pathlib import Path
from typing import Any, Callable, Dict, List, Optional, Tuple

import requests

__all__ = [
    "hot_update",
    "check_all",
    "update_status",
    "package_version",
    "verify_package",
    "ffmpeg_version",
    "deno_version",
    "ffmpeg_path_str",
    "deno_path_str",
    "UPDATES_DIR",
    "PACKAGES",
]

# Veri klasörü (config.py ile aynı mantık).
_DATA_OVERRIDE = os.environ.get("MELODI_DATA", "").strip()
if _DATA_OVERRIDE:
    _DATA_DIR = Path(_DATA_OVERRIDE).expanduser()
elif getattr(sys, "frozen", False):
    _DATA_DIR = Path(sys.executable).resolve().parent / "data"
else:
    _DATA_DIR = Path(__file__).resolve().parent.parent / "data"

UPDATES_DIR = Path(
    (os.environ.get("MELODI_UPDATES_DIR") or "").strip() or _DATA_DIR / "updates"
)

# paket adı (PyPI) -> (import adı, sürüm okuma yolu)
PACKAGES: Dict[str, Tuple[str, str]] = {
    "yt-dlp": ("yt_dlp", "yt_dlp.version"),
    "spotdl": ("spotdl", "spotdl"),
}

_LOCK = threading.Lock()
_CHECK_LOCK = threading.Lock()  # açılış + manuel kontrol aynı anda koşmasın
_STATE_FILE = UPDATES_DIR / "state.json"
_LOG = logging_callable = None  # type: ignore[assignment]


def _log(message: str) -> None:
    try:
        from . import jobs  # döngüsel importu önlemek için geç import

        jobs._log(message)  # type: ignore[attr-defined]
    except Exception:
        pass


def _package_dir(import_name: str) -> Path:
    return UPDATES_DIR / import_name


def _meta_path(import_name: str) -> Path:
    return UPDATES_DIR / f"{import_name}.meta.json"


def _read_meta(import_name: str) -> Dict[str, Any]:
    try:
        return json.loads(_meta_path(import_name).read_text(encoding="utf-8"))
    except Exception:
        return {}


def _write_meta(import_name: str, data: Dict[str, Any]) -> None:
    try:
        UPDATES_DIR.mkdir(parents=True, exist_ok=True)
        _write_atomic(_meta_path(import_name), data)
    except Exception:
        pass


def _read_state() -> Dict[str, Any]:
    try:
        return json.loads(_STATE_FILE.read_text(encoding="utf-8"))
    except Exception:
        return {}


def _write_state(state: Dict[str, Any]) -> None:
    try:
        UPDATES_DIR.mkdir(parents=True, exist_ok=True)
        _write_atomic(_STATE_FILE, state)
    except Exception:
        pass


def _write_atomic(path: Path, data: Dict[str, Any]) -> None:
    """Yarım yazma durumunda dosyanın eski hali korunur."""
    text = json.dumps(data, ensure_ascii=False, indent=2)
    temp = path.with_name(path.name + ".tmp")
    temp.write_text(text, encoding="utf-8")
    os.replace(temp, path)


def _unsafe_member(name: str) -> bool:
    norm = str(name or "").replace("\\", "/")
    return ".." in norm.split("/") or norm.startswith("/")


def _version_tuple(version: str) -> Tuple[int, ...]:
    text = str(version or "").strip().lstrip("vV")
    parts: List[int] = []
    for piece in re.split(r"[.\-+_]", text):
        match = re.match(r"(\d+)", piece)
        parts.append(int(match.group(1)) if match else 0)
    while parts and parts[-1] == 0:
        parts.pop()
    return tuple(parts) or (0,)


def bundled_version(pypi_name: str) -> str:
    """Exe'ye gömülü sürüm (metadata yoksa modülün kendi sürümü)."""
    try:
        return importlib.metadata.version(pypi_name)
    except Exception:
        pass
    # PyInstaller metadata'yı her zaman taşımaz; modülü deneyelim.
    try:
        if pypi_name == "yt-dlp":
            import yt_dlp.version as v

            return str(getattr(v, "__version__", "") or "")
        if pypi_name == "spotdl":
            import spotdl

            return str(getattr(spotdl, "__version__", "") or "")
    except Exception:
        pass
    return ""


def package_version(import_name: str) -> str:
    """Kullanılacak (güncellenmiş veya gömülü) sürüm."""
    meta = _read_meta(import_name)
    version = str(meta.get("version") or "")
    if version and _package_dir(import_name).is_dir() and (_package_dir(import_name) / "__init__.py").exists():
        # bozuk işaretliyse gömülü sürüme dön
        if not meta.get("broken"):
            return version
    bundled = bundled_version(
        "yt-dlp" if import_name == "yt_dlp" else "spotdl"
    )
    if bundled:
        return bundled
    # Metadata yoksa da (ör. spotdl bu ortamda kurulu değil) soru işareti
    # döndürmektense boş bırak; arayüz "?" gösterir.
    return ""


def _spotdl_dir() -> Path:
    """spotdl'nin ffmpeg/Deno'yu yazdığı klasör (~/.spotdl)."""
    try:
        from spotdl.utils.config import get_spotdl_path

        return Path(get_spotdl_path())
    except Exception:
        return Path.home() / ".spotdl"


_FFMPEG_URL = "https://github.com/BtbN/FFmpeg-Builds/releases/download/latest/"
_FFMPEG_FILES = {
    ("windows", "amd64"): "ffmpeg-master-latest-win64-gpl.zip",
    ("windows", "x86_64"): "ffmpeg-master-latest-win64-gpl.zip",
    ("windows", "arm64"): "ffmpeg-master-latest-winarm64-gpl.zip",
    ("linux", "x86_64"): "ffmpeg-master-latest-linux64-gpl.tar.xz",
    ("linux", "amd64"): "ffmpeg-master-latest-linux64-gpl.tar.xz",
    ("linux", "aarch64"): "ffmpeg-master-latest-linuxarm64-gpl.tar.xz",
    ("linux", "arm64"): "ffmpeg-master-latest-linuxarm64-gpl.tar.xz",
    ("darwin", "x86_64"): "ffmpeg-master-latest-macos64-gpl.tar.gz",
    ("darwin", "arm64"): "ffmpeg-master-latest-macosarm64-gpl.tar.gz",
}


def _clear_cache(entry: str) -> None:
    """get_ffmpeg_version önbelleği yanlış sürüm dönmesin."""
    try:
        from spotdl.utils.ffmpeg import get_ffmpeg_version

        get_ffmpeg_version.cache_clear()  # type: ignore[attr-defined]
    except Exception:
        pass
    try:
        from . import jobs

        if entry == "ffmpeg":
            with jobs._ffmpeg_lock:  # type: ignore[attr-defined]
                jobs._ffmpeg = None  # type: ignore[attr-defined]
        elif entry == "deno":
            with jobs._deno_lock:  # type: ignore[attr-defined]
                jobs._deno = None  # type: ignore[attr-defined]
    except Exception:
        pass


def _ffmpeg_latest_tag() -> str:
    """GitHub BtbN latest sürüm kimliği (asset updated_at); yoksa boş."""
    try:
        resp = requests.get(
            "https://api.github.com/repos/BtbN/FFmpeg-Builds/releases/latest",
            timeout=(5, 15),
            headers={"Accept": "application/vnd.github+json"},
        )
        resp.raise_for_status()
        info = resp.json()
    except Exception:
        return ""
    import platform as _pf

    fname = _FFMPEG_FILES.get((_pf.system().lower(), _pf.machine().lower()))
    if not fname:
        return ""
    for asset in info.get("assets") or []:
        if asset.get("name") == fname:
            aid = asset.get("id")
            upd = asset.get("updated_at") or ""
            return f"{aid}:{upd}" if aid else upd
    return ""


def _ffmpeg_tag_local(path: str) -> str:
    meta = UPDATES_DIR / "ffmpeg.meta.json"
    try:
        data = json.loads(meta.read_text(encoding="utf-8"))
        if str(data.get("path") or "") == path:
            return str(data.get("tag") or "")
    except Exception:
        pass
    return ""


def _ffmpeg_tag_save(path: str, tag: str) -> None:
    try:
        UPDATES_DIR.mkdir(parents=True, exist_ok=True)
        _write_atomic(UPDATES_DIR / "ffmpeg.meta.json", {"path": path, "tag": tag})
    except Exception:
        pass


def _install_ffmpeg(path_str: str, dest: Path, label: str, log: Optional[Callable[[str], None]] = None) -> bool:
    """BtbN paketinden ffmpeg'i geçerli yola kurar. Başarısızda False."""
    import platform as _pf
    import shutil as _sh
    import stat as _stat
    import tarfile

    fname = _FFMPEG_FILES.get((_pf.system().lower(), _pf.machine().lower()))
    if not fname:
        return False
    url = _FFMPEG_URL + fname
    logger = log or (lambda _m: None)
    try:
        dest.parent.mkdir(parents=True, exist_ok=True)
        tmp = dest.parent / f".{dest.name}.new"
        logger("ffmpeg: paket indiriliyor (~196 MB)…")
        if not _download(url, tmp, log=logger, label="ffmpeg"):
            logger("ffmpeg: indirme başarısız")
            return False
        staging = dest.parent / f".{dest.name}.staging"
        if staging.exists():
            _sh.rmtree(staging, ignore_errors=True)
        staging.mkdir(parents=True, exist_ok=True)
        # Windows paketi ZIP'tir; tarfile ZIP'i açamaz. Biçime göre seç.
        if fname.lower().endswith(".zip"):
            with zipfile.ZipFile(tmp) as zf:
                for member in zf.namelist():
                    if _unsafe_member(member):
                        _sh.rmtree(staging, ignore_errors=True)
                        tmp.unlink(missing_ok=True)
                        return False
                zf.extractall(staging)
        else:
            with tarfile.open(tmp, "r:*") as tf:
                members = tf.getmembers()
                for member in members:
                    if _unsafe_member(member.name):
                        _sh.rmtree(staging, ignore_errors=True)
                        tmp.unlink(missing_ok=True)
                        return False
                tf.extractall(staging)
        found = None
        for cand in staging.rglob(dest.name):
            if cand.is_file():
                found = cand
                break
        if found is None:
            logger("ffmpeg: paketin içinde ffmpeg bulunamadı")
            _sh.rmtree(staging, ignore_errors=True)
            tmp.unlink(missing_ok=True)
            return False
        staged = dest.parent / f".bin.{dest.name}"
        _sh.copyfile(found, staged)
        try:
            staged.chmod(0o755)
        except Exception:
            pass
        try:
            staged.replace(dest)
        except OSError:
            # Dosya kullanımda olabilir (ör. indirme sürüyor): eski kopyayı
            # kenara alıp yenisini koymayı dene.
            try:
                backup = dest.parent / f".old.{dest.name}"
                if backup.exists():
                    backup.unlink(missing_ok=True)
                dest.rename(backup)
                staged.replace(dest)
            except OSError:
                try:
                    backup = dest.parent / f".old.{dest.name}"
                    if backup.exists() and not dest.exists():
                        backup.replace(dest)
                except OSError:
                    pass
                _sh.rmtree(staging, ignore_errors=True)
                tmp.unlink(missing_ok=True)
                staged.unlink(missing_ok=True)
                return False
        _sh.rmtree(staging, ignore_errors=True)
        tmp.unlink(missing_ok=True)
        return True
    except Exception as exc:
        logger(f"ffmpeg: kurulum hatası ({exc})")
        return False


def _install_deno(dest: Path, latest: str, log: Optional[Callable[[str], None]] = None) -> bool:
    """Deno'nun güncel sürümünü dest yoluna kurar."""
    import shutil as _sh
    import platform as _pf

    logger = log or (lambda _m: None)
    try:
        from spotdl.utils.deno import DENO_RELEASE_URL, DENO_TARGETS

        os_name = _pf.system().lower()
        target = DENO_TARGETS.get(os_name, {}).get(_pf.machine().lower())
        if not target or not latest:
            return False
        url = DENO_RELEASE_URL.format(version=latest, target=target)
        tmp = dest.parent / f".{dest.name}.new"
        logger(f"Deno: {latest} indiriliyor…")
        if not _download(url, tmp, log=logger, label="Deno"):
            return False
        dest.parent.mkdir(parents=True, exist_ok=True)
        with zipfile.ZipFile(tmp) as zf:
            member = next(
                (n for n in zf.namelist() if Path(n).name == dest.name), None
            )
            if member is None:
                tmp.unlink(missing_ok=True)
                return False
            data = zf.read(member)
        write_to = dest.parent / f".{dest.name}.new2"
        write_to.write_bytes(data)
        if os_name in ("linux", "darwin"):
            try:
                write_to.chmod(write_to.stat().st_mode | 0o111)
            except Exception:
                pass
        try:
            write_to.replace(dest)
        except OSError:
            write_to.unlink(missing_ok=True)
            tmp.unlink(missing_ok=True)
            return False
        tmp.unlink(missing_ok=True)
        return True
    except Exception:
        return False


def ffmpeg_path_str() -> str:
    """Kullanılan ffmpeg yolu (yoksa boş). Önce önbellek, sonra spotdl."""
    try:
        from . import jobs

        cached = jobs.ffmpeg_cached()
        if cached:
            return str(cached)
    except Exception:
        pass
    try:
        from spotdl.utils.ffmpeg import get_ffmpeg_path

        found = get_ffmpeg_path()
        return str(found) if found else ""
    except Exception:
        return ""


def deno_path_str() -> str:
    """Kullanılan Deno yolu (yoksa boş). Önce önbellek, sonra spotdl."""
    try:
        from . import jobs

        cached = jobs.deno_cached()
        if cached:
            return str(cached)
    except Exception:
        pass
    try:
        from spotdl.utils.deno import get_deno_path

        found = get_deno_path()
        return str(found) if found else ""
    except Exception:
        return ""


def ffmpeg_version() -> str:
    """ffmpeg sürümü (örn. "4.4"); bulunamazsa boş.

    spotdl 4.6'nın VERSION_REGEX'i "ffmpeg version N-..." gibi
    snapshot sürümlerini tanımaz; orada ilk satırı el ile çözeriz.
    """
    path = ffmpeg_path_str()
    if not path:
        return ""
    try:
        from spotdl.utils.ffmpeg import get_ffmpeg_version

        version, _year = get_ffmpeg_version(path)
        if version:
            return str(version)
    except Exception:
        pass
    try:
        completed = subprocess.run(
            [path, "-version"],
            capture_output=True,
            text=True,
            timeout=10,
            **subprocess_kwargs(),
        )
        out = (completed.stdout or "").strip().splitlines()
        if out:
            first = out[0]
            import re as _re

            m = _re.search(r"ffmpeg version\s+(\S+)", first)
            if m:
                tok = m.group(1).strip()
                # "4.4-static" -> "4.4"; "N-129927-..." aynen kalır
                tok = tok.split("-static")[0]
                return tok
    except Exception:
        pass
    return ""


def deno_version() -> str:
    """Deno sürümü (örn. "2.1.4"); bulunamazsa boş."""
    path = deno_path_str()
    if not path:
        return ""
    try:
        completed = subprocess.run(
            [path, "--version"],
            capture_output=True,
            text=True,
            timeout=10,
            **subprocess_kwargs(),
        )
        out = (completed.stdout or "").strip().splitlines()
        if out:
            # ilk satır: "deno 2.1.4 (stable, ...)"
            parts = out[0].split()
            if len(parts) >= 2:
                return parts[1]
    except Exception:
        pass
    return ""


def update_status() -> Dict[str, Any]:
    """Hangi paketler güncel, hangileri değil?"""
    out: Dict[str, Any] = {}
    for pypi_name, (import_name, _path) in PACKAGES.items():
        current = package_version(import_name)
        bundled = bundled_version(pypi_name)
        meta = _read_meta(import_name)
        out[pypi_name] = {
            "current": current,
            "bundled": bundled,
            "updated": bool(meta.get("version")) and meta.get("version") != bundled and not meta.get("broken"),
            "broken": bool(meta.get("broken")),
        }
    out["ffmpeg"] = {"current": ffmpeg_version(), "path": ffmpeg_path_str()}
    out["deno"] = {"current": deno_version(), "path": deno_path_str()}
    return out


def _sha256_file(path: Path) -> str:
    digest = hashlib.sha256()
    with path.open("rb") as handle:
        for chunk in iter(lambda: handle.read(1024 * 1024), b""):
            digest.update(chunk)
    return digest.hexdigest()


def _valid_zip(path: Path) -> bool:
    try:
        with zipfile.ZipFile(path) as archive:
            return archive.testzip() is None and len(archive.namelist()) > 0
    except Exception:
        return False


def _latest_wheel(pypi_name: str) -> Optional[Dict[str, Any]]:
    """PyPI'dan en güncel tekerlek bilgisini alır."""
    try:
        response = requests.get(
            f"https://pypi.org/pypi/{pypi_name}/json", timeout=(5, 15)
        )
        response.raise_for_status()
        info = response.json()
    except Exception:
        return None
    version = str(info.get("info", {}).get("version") or "")
    wheels = [u for u in info.get("urls", []) if u.get("filename", "").endswith(".whl")]
    if not version or not wheels:
        return None
    # İlk tekerlek her zaman doğru olmayabilir; evrensel (py3-none-any) olanı seç.
    # Evrensel tekerlek yoksa platform tekerleğini tahmin etme: yanlış paket
    # eski sürümü bozabilir. Bilgi alınamadı say, eski sürüm kalsın.
    wheel = next(
        (u for u in wheels if "none-any" in u.get("filename", "")),
        None,
    )
    if wheel is None:
        return None
    return {
        "version": version,
        "url": wheel.get("url", ""),
        "sha256": (wheel.get("digests") or {}).get("sha256", ""),
        "filename": wheel.get("filename", ""),
    }


def _download(url: str, dest: Path, log: Optional[Callable[[str], None]] = None, label: str = "") -> bool:
    """Dosyayı indirir; bütünlüğü doğrular.

    timeout=(5, 15): bağlantı 5 sn, her parça 15 sn içinde gelmezse
    indirme kopuk sayılır. Eski tek değer (120) kopuk bağlantıyı
    dakika dakika bekletiyordu.
    """
    try:
        dest.parent.mkdir(parents=True, exist_ok=True)
        written = 0
        with requests.get(url, timeout=(5, 15), stream=True) as response:
            response.raise_for_status()
            total = int(response.headers.get("Content-Length") or 0)
            with dest.open("wb") as handle:
                for chunk in response.iter_content(1024 * 512):
                    if chunk:
                        handle.write(chunk)
                        written += len(chunk)
                        if log is not None and total:
                            mb = written / (1024 * 1024)
                            tmb = total / (1024 * 1024)
                            log(f"{label}: indiriliyor {mb:.0f}/{tmb:.0f} MB")
        return dest.exists() and dest.stat().st_size > 0 and (not total or written >= total)
    except Exception:
        return False


def _extract_wheel(wheel_path: Path, import_name: str) -> bool:
    """Tekerleği paketin klasörüne güvenli şekilde çıkarır."""
    target = _package_dir(import_name)
    staging = UPDATES_DIR / f".{import_name}.staging"
    try:
        if staging.exists():
            shutil.rmtree(staging, ignore_errors=True)
        staging.mkdir(parents=True, exist_ok=True)
        with zipfile.ZipFile(wheel_path) as archive:
            bad = None
            for member in archive.infolist():
                name = member.filename
                if ".." in name.replace("\\", "/").split("/") or name.startswith("/") or name.startswith("\\"):
                    bad = name
                    break
            if bad:
                shutil.rmtree(staging, ignore_errors=True)
                return False
            archive.extractall(staging)
        extracted = staging / import_name
        if not extracted.is_dir():
            shutil.rmtree(staging, ignore_errors=True)
            return False
        if target.exists():
            backup = UPDATES_DIR / f".{import_name}.bak"
            if backup.exists():
                shutil.rmtree(backup, ignore_errors=True)
            try:
                target.rename(backup)
            except OSError:
                shutil.rmtree(target, ignore_errors=True)
        try:
            extracted.rename(target)
        except OSError:
            backup = UPDATES_DIR / f".{import_name}.bak"
            if backup.is_dir() and not target.exists():
                try:
                    backup.rename(target)
                except OSError:
                    pass
            shutil.rmtree(staging, ignore_errors=True)
            return False
        shutil.rmtree(staging, ignore_errors=True)
        return True
    except Exception:
        shutil.rmtree(staging, ignore_errors=True)
        return False


def _test_import(import_name: str, timeout: int = 20) -> bool:
    """Yeni sürümü ayrı süreçte dener: import edilebiliyor mu?

    Dondurulmuş exe'de sys.executable uygulamanın kendisidir; kodu
    çalıştırmak yerine uygulamayı ikinci kez açmaya kalkar. Orada
    doğrulama yalnızca dosyaların varlığıyla yapılır.
    """
    package_dir = _package_dir(import_name)
    if not package_dir.is_dir():
        return False
    if getattr(sys, "frozen", False):
        return (package_dir / "__init__.py").is_file()
    code = (
        "import sys; sys.path.insert(0, %r); "
        "import %s; print('OK')" % (str(package_dir.parent), import_name)
    )
    try:
        completed = subprocess.run(
            [sys.executable, "-c", code],
            capture_output=True,
            text=True,
            timeout=timeout,
            **subprocess_kwargs(),
        )
        return completed.returncode == 0 and "OK" in (completed.stdout or "")
    except Exception:
        return False


def subprocess_kwargs() -> Dict[str, Any]:
    """Windows'ta konsol penceresi açmayı engeller."""
    kwargs: Dict[str, Any] = {"creationflags": 0}
    if os.name == "nt":
        kwargs["creationflags"] = 0x08000000  # CREATE_NO_WINDOW
    return kwargs


def verify_package(import_name: str) -> bool:
    """Kayıtlı sürümü doğrular (dosyalar sağlam mı, import oluyor mu?)."""
    return _test_import(import_name)


def _ensure_path() -> None:
    """Güncellenmiş paketleri import yolunun en başına koyar.

    Paket klasörünün kendisi değil, üst klasörü yola girer; böylece
    "import yt_dlp" güncellenmiş klasörü bulur.
    """
    if not UPDATES_DIR.exists():
        return
    for _pypi, (import_name, _src) in PACKAGES.items():
        target = _package_dir(import_name)
        if target.is_dir() and (target / "__init__.py").exists():
            meta = _read_meta(import_name)
            if meta.get("broken"):
                continue
            parent = str(target.parent)
            if parent not in sys.path:
                sys.path.insert(0, parent)


_ensured = False
_ensure_lock = threading.Lock()


def ensure_updated_packages() -> None:
    """Açılışta bir kez: kayıtlı güncellemeyi doğrular, bozuksa gömülü sürüme döner."""
    global _ensured
    with _ensure_lock:
        if _ensured:
            return
        _ensured = True
        _validate_updated_packages()
        _ensure_path()


def _validate_updated_packages() -> None:
    """Kayıtlı paket bozuksa mark_broken ile devre dışı bırak."""
    if not UPDATES_DIR.exists():
        return
    for _pypi, (import_name, _src) in PACKAGES.items():
        target = _package_dir(import_name)
        meta = _read_meta(import_name)
        if not (target.is_dir() and (target / "__init__.py").exists()):
            continue
        if meta.get("broken"):
            continue
        if not verify_package(import_name):
            try:
                mark_broken(import_name)
            except Exception:
                pass


def mark_broken(import_name: str) -> None:
    """Bozuk sürümü devre dışı bırakır; gömülü sürüme dönülür."""
    meta = _read_meta(import_name)
    meta["broken"] = True
    _write_meta(import_name, meta)
    target = _package_dir(import_name)
    if target.exists():
        try:
            target.rename(UPDATES_DIR / f".{import_name}.broken")
        except Exception:
            shutil.rmtree(target, ignore_errors=True)


def hot_update(log: Optional[Callable[[str], None]] = None) -> Dict[str, Any]:
    """yt-dlp ve spotdl'yi en güncel sürümüne çeker.

    Returns: {"updated": [...], "skipped": [...], "failed": [...]}
    """
    logger = log or (lambda _m: None)
    with _LOCK:
        results: Dict[str, Any] = {"updated": [], "skipped": [], "failed": []}
        UPDATES_DIR.mkdir(parents=True, exist_ok=True)
        for pypi_name, (import_name, _src) in PACKAGES.items():
            current = package_version(import_name)
            latest = _latest_wheel(pypi_name)
            if latest is None:
                logger(f"{pypi_name}: sürüm bilgisi alınamadı, atlandı")
                results["failed"].append(pypi_name)
                continue
            latest_version = latest["version"]
            if current and _version_tuple(latest_version) <= _version_tuple(current):
                logger(f"{pypi_name}: zaten güncel ({current})")
                results["skipped"].append(pypi_name)
                continue

            logger(f"{pypi_name} güncelleniyor: {current or '?'} -> {latest_version}")
            wheel_path = UPDATES_DIR / f".{import_name}-{latest_version}.whl"
            try:
                if not _download(latest["url"], wheel_path):
                    logger(f"{pypi_name}: indirme başarısız, eski sürüm kalıyor")
                    results["failed"].append(pypi_name)
                    continue
                expected = (latest.get("sha256") or "").lower()
                if expected and _sha256_file(wheel_path) != expected:
                    logger(f"{pypi_name}: bütünlük doğrulanamadı, eski sürüm kalıyor")
                    results["failed"].append(pypi_name)
                    wheel_path.unlink(missing_ok=True)
                    continue
                if not _valid_zip(wheel_path):
                    logger(f"{pypi_name}: dosya bozuk, eski sürüm kalıyor")
                    results["failed"].append(pypi_name)
                    wheel_path.unlink(missing_ok=True)
                    continue
                if not _extract_wheel(wheel_path, import_name):
                    logger(f"{pypi_name}: açılamadı, eski sürüm kalıyor")
                    results["failed"].append(pypi_name)
                    continue
                wheel_path.unlink(missing_ok=True)

                if _test_import(import_name):
                    backup = UPDATES_DIR / f".{import_name}.bak"
                    if backup.exists():
                        shutil.rmtree(backup, ignore_errors=True)
                    _write_meta(
                        import_name,
                        {
                            "version": latest_version,
                            "pypi": pypi_name,
                            "broken": False,
                            "updated_at": __import__("time").strftime("%Y-%m-%d %H:%M:%S"),
                        },
                    )
                    logger(f"{pypi_name}: {latest_version} kuruldu, bir sonraki açılışta kullanılacak")
                    results["updated"].append(pypi_name)
                else:
                    logger(f"{pypi_name}: yeni sürüm denenemedi, eski sürüm kalıyor")
                    shutil.rmtree(_package_dir(import_name), ignore_errors=True)
                    backup = UPDATES_DIR / f".{import_name}.bak"
                    if backup.is_dir():
                        try:
                            backup.rename(_package_dir(import_name))
                        except OSError:
                            pass
                    results["failed"].append(pypi_name)
            except Exception as exc:  # asla uygulamayı bozma
                logger(f"{pypi_name}: hata ({exc}), eski sürüm kalıyor")
                results["failed"].append(pypi_name)
                try:
                    wheel_path.unlink(missing_ok=True)
                except Exception:
                    pass
        return results


def check_all(log: Optional[Callable[[str], None]] = None) -> Dict[str, Any]:
    """Dört aracı birden kontrol eder ve yenisi varsa günceller.

    - yt-dlp / spotdl: PyPI'dan yeni sürüm indirilir (hot_update).
    - ffmpeg: BtbN güncel sürümü indirilir.
    - Deno: download_deno ile en güncel sürüme çekilir.

    Dönüş: {"updated": [...], "skipped": [...], "failed": [...]}

    Açılışta otomatik çağrılmak için check_on_startup() de bunu kullanır.
    """

    logger = log or (lambda _m: None)
    if not _CHECK_LOCK.acquire(blocking=False):
        logger("Güncelleme kontrolü zaten sürüyor, ikinci kontrol atlandı")
        return {"updated": [], "skipped": [], "failed": [], "busy": True}
    try:
        return _check_all_inner(logger, log)
    finally:
        _CHECK_LOCK.release()


def _check_all_inner(logger, log) -> Dict[str, Any]:
    results: Dict[str, Any] = {"updated": [], "skipped": [], "failed": []}

    try:
        logger("Kontrol başladı: yt-dlp ve spotdl bakılıyor…")
    except Exception:
        pass

    # 1) yt-dlp + spotdl
    try:
        ensure_updated_packages()
        py = hot_update(log)
        results["updated"].extend(py.get("updated") or [])
        results["skipped"].extend(py.get("skipped") or [])
        results["failed"].extend(py.get("failed") or [])
    except Exception as exc:
        logger(f"Paket güncellemesi hata verdi: {exc}")
        results["failed"].append("yt-dlp/spotdl")

    # 2) ffmpeg: spotdl'nin kendi sabit 4.4'ü yerine BtbN/FFmpeg-Builds latest.
    try:
        from . import jobs

        logger("ffmpeg kontrol ediliyor…")
        spot = _spotdl_dir()
        exe_name = "ffmpeg.exe" if _os_name() == "windows" else "ffmpeg"
        dest = spot / exe_name
        before = ffmpeg_version()
        # Önce spotdl'nin kendi (gömülü/güncel) ffmpeg yolunu al.
        try:
            from spotdl.utils.ffmpeg import get_ffmpeg_path

            found = get_ffmpeg_path()
        except Exception:
            found = None
        cur_path = str(found) if found else (str(dest) if dest.is_file() else "")
        cur_tag = _ffmpeg_tag_local(cur_path) if cur_path else ""
        # sistemde kurulu ffmpeg'i değil, spotdl klasöründeki taşıma sürümü hedefle
        if dest.is_file():
            cur_path = str(dest)
            cur_tag = _ffmpeg_tag_local(cur_path)
        latest_tag = _ffmpeg_latest_tag()
        if latest_tag and cur_tag == latest_tag and cur_path == str(dest):
            logger(f"ffmpeg zaten en güncel ({before or '?'})")
            results["skipped"].append("ffmpeg")
        elif latest_tag and _install_ffmpeg(cur_path or str(dest), dest, "ffmpeg", log=logger):
            _ffmpeg_tag_save(str(dest), latest_tag)
            _clear_cache("ffmpeg")
            try:
                with jobs._ffmpeg_lock:  # type: ignore[attr-defined]
                    jobs._ffmpeg = str(dest)  # type: ignore[attr-defined]
            except Exception:
                pass
            after = ffmpeg_version()
            logger(f"ffmpeg güncellendi: {before or '?'} -> {after or '?'}")
            results["updated"].append("ffmpeg")
        else:
            # İnternet/etiket yok: spotdl'nin sabit 4.4 indiricisini ÇAĞIRMA.
            # Var olan ffmpeg korunur; hiç yoksa başarısız sayılır.
            if cur_path:
                logger("ffmpeg güncellenemedi, mevcut sürüm kullanılıyor")
                results["skipped"].append("ffmpeg")
            else:
                logger("ffmpeg bulunamadı ve indirilemedi")
                results["failed"].append("ffmpeg")
    except Exception as exc:
        logger(f"ffmpeg: {exc}")
        results["failed"].append("ffmpeg")

    # 3) Deno: dl.deno.land/release-latest.txt ile sürüm karşılaştır.
    logger("Deno kontrol ediliyor…")
    try:
        from . import jobs

        spot = _spotdl_dir()
        exe_name = "deno.exe" if _os_name() == "windows" else "deno"
        dest = spot / exe_name
        before = deno_version()
        latest = ""
        try:
            resp = requests.get(
                "https://dl.deno.land/release-latest.txt", timeout=(5, 15)
            )
            resp.raise_for_status()
            latest = resp.text.strip()
        except Exception:
            latest = ""
        if latest and before and _norm_ver(before) == _norm_ver(latest):
            logger(f"Deno zaten en güncel ({before})")
            results["skipped"].append("Deno")
        elif latest and _install_deno(dest, latest, log=logger):
            _clear_cache("deno")
            try:
                with jobs._deno_lock:  # type: ignore[attr-defined]
                    jobs._deno = str(dest)  # type: ignore[attr-defined]
            except Exception:
                pass
            after = deno_version()
            logger(f"Deno güncellendi: {before or '?'} -> {after or latest}")
            results["updated"].append("Deno")
        else:
            # Başarısız: mevcut kopyayı koru (yoksa indiriciyi dene).
            try:
                fresh = jobs.deno_path(auto_install=True)
            except Exception:
                fresh = None
            if fresh:
                logger("Deno mevcut sürümle devam ediyor")
                results["skipped"].append("Deno")
            else:
                logger("Deno bulunamadı")
                results["failed"].append("Deno")
    except Exception as exc:
        logger(f"Deno: {exc}")
        results["failed"].append("Deno")

    logger("Kontrol bitti.")
    return results


def _os_name() -> str:
    import platform as _pf

    return _pf.system().lower()


def _norm_ver(v: str) -> str:
    return (v or "").strip().lstrip("v")


def check_on_startup(log: Optional[Callable[[str], None]] = None) -> None:
    """Açılışta arka planda güncelleme dener (uygulamayı yavaşlatmaz)."""
    def _run() -> None:
        try:
            ensure_updated_packages()
            check_all(log)
        except Exception:
            pass

    thread = threading.Thread(
        target=_run, name="melodi-update-check", daemon=True
    )
    thread.start()
