"""Kullanıcı ayarlarını data/config.json içinde saklar."""

from __future__ import annotations

import json
import os
import platform
import sys
import threading
from pathlib import Path
from typing import Any, Dict

__all__ = ["load_config", "save_config", "DEFAULT_OUTPUT", "QUALITIES", "COLUMN_KEYS"]

_LOCK = threading.RLock()

# Exe olarak çalışırken ayarlar exe'nin yanındaki data klasörüne yazılır.
if getattr(sys, "frozen", False):
    PROJECT_DIR = Path(sys.executable).resolve().parent
else:
    PROJECT_DIR = Path(__file__).resolve().parent.parent

# Başlatıcı MELODI_DATA verirse ayarlar oraya yazılır. Böylece yeni sürüm
# derlendiğinde eski ayarlar ve indirme kayıtları silinmez.
_DATA_OVERRIDE = os.environ.get("MELODI_DATA", "").strip()
DATA_DIR = Path(_DATA_OVERRIDE).expanduser() if _DATA_OVERRIDE else PROJECT_DIR / "data"
CONFIG_FILE = DATA_DIR / "config.json"

def _default_output() -> Path:
    r"""Varsayılan indirme klasörü: Windows'ta D:\Müzik, yoksa Kullanıcı\Müzik."""

    if platform.system() == "Windows":
        if Path("D:\\").exists():
            return Path("D:\\Müzik")
        music = Path.home() / "Music"
        return music if music.exists() else Path.home() / "Downloads"
    music = Path.home() / "Music"
    return music if music.exists() else Path.home() / "Downloads"


DEFAULT_OUTPUT = _default_output()

# Eski sürümün varsayılanı: kullanıcı ayarı değiştirmediyse yeni varsayılana geçilir.
_OLD_DEFAULT = Path.home() / "Downloads" / "Spotify Indirmeleri"

# arayüzdeki anahtar -> (spotdl formatı, bitrate, etiket)
QUALITIES: Dict[str, Dict[str, str]] = {
    "mp3-320": {"format": "mp3", "bitrate": "320k", "label": "MP3 · 320 kbps (en yüksek)"},
    "mp3-192": {"format": "mp3", "bitrate": "192k", "label": "MP3 · 192 kbps"},
    "m4a-256": {"format": "m4a", "bitrate": "256k", "label": "M4A · 256 kbps"},
    "flac": {"format": "flac", "bitrate": "disable", "label": "FLAC · kayıpsız kapsayıcı"},
    "opus-160": {"format": "opus", "bitrate": "160k", "label": "OPUS · 160 kbps (küçük dosya)"},
}

# Şarkılar penceresindeki sürüklenebilir sütunlar.
COLUMN_KEYS = ("name", "number", "duration", "status")
_COLUMN_WIDTH_DEFAULTS = {"name": 0, "number": 48, "duration": 60, "status": 120}

DEFAULTS: Dict[str, Any] = {
    "output_dir": str(DEFAULT_OUTPUT),
    "quality": "mp3-320",
    # Boş = sistem teması otomatik; "win10"/"win11" = kullanıcının seçimi.
    "theme": "",
    "column_order": list(COLUMN_KEYS),
    "column_widths": dict(_COLUMN_WIDTH_DEFAULTS),
    # İndirme bitince Windows bildirimi gösterilsin mi?
    "notify": True,
}

THEMES = ("win10", "win11")


def load_config() -> Dict[str, Any]:
    """Ayarları okur; eksik alanları varsayılanla tamamlar."""

    config = dict(DEFAULTS)
    with _LOCK:
        try:
            if CONFIG_FILE.exists():
                stored = json.loads(CONFIG_FILE.read_text(encoding="utf-8"))
                if isinstance(stored, dict):
                    config.update({key: value for key, value in stored.items() if key in DEFAULTS})
        except (OSError, ValueError):
            pass

    if config.get("quality") not in QUALITIES:
        config["quality"] = DEFAULTS["quality"]

    if config.get("theme") not in THEMES and config.get("theme") != "":
        config["theme"] = ""

    _order = config.get("column_order")
    if not isinstance(_order, list):
        _order = []
    _order = [str(k) for k in _order if str(k) in COLUMN_KEYS]
    for _k in COLUMN_KEYS:
        if _k not in _order:
            _order.append(_k)
    config["column_order"] = _order

    _widths = config.get("column_widths")
    if not isinstance(_widths, dict):
        _widths = {}
    _clean = dict(_COLUMN_WIDTH_DEFAULTS)
    for _k in COLUMN_KEYS:
        try:
            _v = int(_widths.get(_k) or 0)
        except (TypeError, ValueError):
            _v = 0
        if _v > 0:
            # Dev değer pencere düzenini bozar; makul üst sınır uygula.
            _clean[_k] = min(_v, 4000)
    config["column_widths"] = _clean

    _raw_output = config.get("output_dir")
    output = _raw_output.strip() if isinstance(_raw_output, str) else ""
    config["output_dir"] = str(Path(output).expanduser()) if output else str(DEFAULT_OUTPUT)

    # Eski varsayılan klasör kayıtlıysa yeni varsayılana taşı.
    try:
        if Path(config["output_dir"]).resolve() == _OLD_DEFAULT.resolve():
            config["output_dir"] = str(DEFAULT_OUTPUT)
    except OSError:
        pass
    return config


def save_config(update: Dict[str, Any]) -> Dict[str, Any]:
    """Ayarları kaydeder ve güncel hali döndürür."""

    # Okuma + yazma aynı kilit altında: iki kayıt birbirini ezmesin.
    with _LOCK:
        config = load_config()
        for key in DEFAULTS:
            if key in update and update[key] is not None:
                config[key] = update[key]

        if config.get("quality") not in QUALITIES:
            config["quality"] = DEFAULTS["quality"]

        if config.get("theme") not in THEMES and config.get("theme") != "":
            config["theme"] = ""

        _raw_output = config.get("output_dir")
        output = _raw_output.strip() if isinstance(_raw_output, str) else ""
        config["output_dir"] = str(Path(output).expanduser()) if output else str(DEFAULT_OUTPUT)

        temp = CONFIG_FILE.with_name(CONFIG_FILE.name + ".tmp")
        try:
            DATA_DIR.mkdir(parents=True, exist_ok=True)
            temp.write_text(
                json.dumps(config, indent=2, ensure_ascii=False), encoding="utf-8"
            )
            os.replace(temp, CONFIG_FILE)
        except OSError:
            try:
                temp.unlink()
            except OSError:
                pass
        return config

