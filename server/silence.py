"""Yardımcı programların (ffmpeg, yt-dlp, deno) konsol penceresi açmasını engeller.

Uygulama pencereli (konsolsuz) çalışır. Bu durumda Windows, başlattığı her
konsol programı için siyah bir pencere açar. İndirme sırasında bu pencereler
sürekli açılıp kapanır. `install()` bütün alt süreçlere "penceresiz çalış"
bayrağını ekler.
"""

from __future__ import annotations

import os
import subprocess

__all__ = ["install"]

# Windows: yeni konsol açma, pencere gösterme.
CREATE_NO_WINDOW = 0x08000000

_installed = False


def install() -> None:
    """Windows'ta bütün alt süreçleri penceresiz başlatır (bir kez)."""

    global _installed
    if _installed or os.name != "nt":
        return

    original = subprocess.Popen.__init__

    def __init__(self, *args, **kwargs):  # type: ignore[no-untyped-def]
        flags = kwargs.get("creationflags") or 0
        kwargs["creationflags"] = flags | CREATE_NO_WINDOW
        original(self, *args, **kwargs)

    subprocess.Popen.__init__ = __init__  # type: ignore[method-assign]
    _installed = True
