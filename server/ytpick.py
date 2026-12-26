"""YouTube arama sonuçlarını süzer: resmî video klip sürümlerini eler.

Video kliplerin başında ve sonunda müzik olmayan bölümler olur; dosya süresi
Spotify'daki şarkı süresinden uzun çıkar. Bu modül süreye ve başlığa bakarak
klip sürümlerini listeden çıkarır. Uygun başka sonuç yoksa eski davranış korunur.
"""

from __future__ import annotations

import re
from typing import Any, List

__all__ = ["install", "filter_results"]

# Video klip / resmî video işaretleri
_CLIP_RE = re.compile(
    r"\b(?:"
    r"official\s+(?:music\s+)?video|music\s+video|video\s*klip|video\s*clip|"
    r"videoclip|v[ií]deo\s*oficial|clip\s*officiel|official\s*clip|"
    r"clip\s*ufficiale|official\s*4k|m/v"
    r")\b",
    re.IGNORECASE,
)
# Şarkı sözü / ses kaydı işaretleri: bunlar klip sayılmaz
_CLEAN_RE = re.compile(
    r"\b(?:lyrics?|letra|s[oö]zleri|audio|topic|visuali[sz]er|ses\s*kayd[ıi])\b",
    re.IGNORECASE,
)

# Süre farkı bu kadar saniyeyi geçerse sonuç elenir.
_MAX_DIFF = 12


def _is_clip(title: str) -> bool:
    """Başlık video klip gibi mi görünüyor?"""

    if not _CLIP_RE.search(title):
        return False
    if _CLEAN_RE.search(title):
        return False
    return True


def _duration(value: Any) -> int:
    try:
        return int(value or 0)
    except (TypeError, ValueError):
        return 0


def filter_results(song: Any, results: List[Any]) -> List[Any]:
    """Klip ve süresi tutmayan sonuçları çıkarır.

    Eleme sonrası liste boş kalırsa, indirme bozulmasın diye eski liste döner.
    """

    if not results:
        return results

    expected = _duration(getattr(song, "duration", 0))
    kept: List[Any] = []

    for result in results:
        title = str(getattr(result, "name", "") or "")
        if _is_clip(title):
            continue

        length = _duration(getattr(result, "duration", 0))
        if expected and length and abs(length - expected) > _MAX_DIFF:
            continue

        kept.append(result)

    return kept or results


def strict_results(song: Any, results: List[Any]) -> List[Any]:
    """Klip ve süre filtresini kesin uygular (yedek liste yok)."""
    if not results:
        return results
    expected = _duration(getattr(song, "duration", 0))
    kept: List[Any] = []
    for result in results:
        if _is_clip(str(getattr(result, "name", "") or "")):
            continue
        length = _duration(getattr(result, "duration", 0))
        if expected and length and abs(length - expected) > _MAX_DIFF:
            continue
        kept.append(result)
    return kept


_installed = False


def install() -> None:
    """spotdl'nin sonuç sıralamasını süzgeçle sarar (bir kez)."""

    global _installed
    if _installed:
        return

    from spotdl.providers.audio import base as base_module

    original = base_module.order_results

    def order_results(results: List[Any], song: Any, search_query: Any = None) -> Any:
        return original(filter_results(song, results), song, search_query)

    base_module.order_results = order_results
    _installed = True
