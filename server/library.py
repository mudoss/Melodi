"""Daha önce indirilmiş şarkıları hatırlar.

Aynı playlist tekrar indirilince eski şarkılar atlanır, yalnızca yeni eklenenler
iner. Kayıt `data/library.json` dosyasında tutulur. Dosya silinmişse kayıt
düşer ve şarkı yeniden iner.
"""

from __future__ import annotations

import json
import os
import threading
from pathlib import Path
from typing import Any, Dict, List

from .config import DATA_DIR

__all__ = ["existing_files", "quality_changed", "remember"]

FILE = DATA_DIR / "library.json"
_LOCK = threading.Lock()


def _read() -> Dict[str, Any]:
    try:
        data = json.loads(FILE.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return {}
    folders = data.get("folders") if isinstance(data, dict) else None
    return folders if isinstance(folders, dict) else {}


def _write(folders: Dict[str, Any]) -> None:
    """Kaydı geçici dosyaya yazıp yerine koyar.

    Böylece yazma yarıda kalırsa (kapanma, elektrik kesintisi) eski kayıt
    bozulmaz.
    """

    temp = FILE.with_name(FILE.name + ".tmp")
    try:
        DATA_DIR.mkdir(parents=True, exist_ok=True)
        temp.write_text(
            json.dumps({"version": 1, "folders": folders}, ensure_ascii=False),
            encoding="utf-8",
        )
        os.replace(temp, FILE)
    except OSError:
        try:
            temp.unlink()
        except OSError:
            pass


def _safe_entry_name(name: str) -> str:
    """Kayıtlı dosya adı yalnızca dosya adıdır; yol olamaz."""
    # Hem / hem \ ayır: kayıt hangi işletim sisteminde yazılırsa yazılsın,
    # ters eğik çizgili yol da burada kesilir.
    clean = str(name or "").replace("\\", "/").rsplit("/", 1)[-1].strip(" .")
    if clean in ("", ".", ".."):
        return ""
    return clean


def _key(folder: Path) -> str:
    try:
        return str(folder.resolve())
    except OSError:
        return str(folder)


def existing_files(folder: Path, quality: str, track_ids: List[str]) -> Dict[str, str]:
    """Daha önce inen şarkıları tek okumada bulur: {şarkı kimliği: dosya adı}."""

    wanted = {str(track_id) for track_id in track_ids if track_id}
    if not wanted:
        return {}

    folder_key = _key(folder)
    found: Dict[str, str] = {}

    with _LOCK:
        folders = _read()
        songs = folders.get(folder_key)
        if not isinstance(songs, dict):
            return {}

        removed = False
        for track_id in wanted:
            entry = songs.get(track_id)
            if not isinstance(entry, dict):
                continue

            name = _safe_entry_name(str(entry.get("file") or ""))
            # Kalite değiştiyse yeniden indirilir.
            if not name or entry.get("quality") != quality:
                continue

            if (folder / name).exists():
                found[track_id] = name
            else:
                # Dosya silinmiş: kaydı temizle, şarkı yeniden insin.
                songs.pop(track_id, None)
                removed = True

        if removed:
            _write(folders)

    return found


def quality_changed(folder: Path, quality: str, track_ids: List[str]) -> bool:
    """Kayıtlı şarkı başka kalitede mi inmiş?

    Kalite değiştirilince dosya aynı adla yeniden indirilir; aksi halde
    spotdl var olan dosyayı atlar ve kullanıcı eski kaliteyi almaya devam eder.
    """

    wanted = {str(track_id) for track_id in track_ids if track_id}
    if not wanted:
        return False

    folder_key = _key(folder)
    with _LOCK:
        songs = _read().get(folder_key)
        if not isinstance(songs, dict):
            return False

        for track_id in wanted:
            entry = songs.get(track_id)
            if not isinstance(entry, dict):
                continue
            name = _safe_entry_name(str(entry.get("file") or ""))
            if not name or entry.get("quality") == quality:
                continue
            if (folder / name).exists():
                return True

    return False


def remember(folder: Path, track_id: str, quality: str, file_name: str) -> None:
    """İnen şarkıyı kaydeder."""

    if not track_id or not file_name:
        return
    file_name = _safe_entry_name(file_name)
    if not file_name:
        return

    folder_key = _key(folder)
    with _LOCK:
        folders = _read()
        songs = folders.get(folder_key)
        if not isinstance(songs, dict):
            songs = {}
            folders[folder_key] = songs
        songs[track_id] = {"file": file_name, "quality": quality}
        _write(folders)
