"""Windows bildirimleri.

İndirme bitince Windows'un kendi bildirim merkezine (sağ alttaki bildirimler)
yerel bir toast gönderir. Ek paket gerekmez: Windows'un kendi PowerShell'i
WinRT bildirim API'sini çağırır.

`toast()` Windows dışında veya başarısız olursa False döner; çağıran taraf
kendi yedek bildirim yöntemini kullanabilir.
"""

from __future__ import annotations

import os
import subprocess
from pathlib import Path

from .config import DATA_DIR

__all__ = ["toast"]

_CREATE_NO_WINDOW = 0x08000000

# Tek tırnaklı here-string: içindeki $ ve " karakterleri genişletilmez.
# XML metni önceden kaçırılır.
_SCRIPT = """$ErrorActionPreference = 'Stop'
try {{
    [Windows.UI.Notifications.ToastNotificationManager, Windows.UI.Notifications, ContentType = WindowsRuntime] | Out-Null
    [Windows.Data.Xml.Dom.XmlDocument, Windows.Data.Xml.Dom.XmlDocument, ContentType = WindowsRuntime] | Out-Null
    $xml = New-Object Windows.Data.Xml.Dom.XmlDocument
    $xml.LoadXml(@'
<toast><visual><binding template="ToastGeneric"><text>{title}</text><text>{message}</text></binding></visual></toast>
'@)
    $toast = [Windows.UI.Notifications.ToastNotification]::new($xml)
    [Windows.UI.Notifications.ToastNotificationManager]::CreateToastNotifier('Melodi').Show($toast)
}} catch {{
    exit 1
}}
"""


def _xml_escape(text: str) -> str:
    return (
        str(text or "")
        .replace("&", "&amp;")
        .replace("<", "&lt;")
        .replace(">", "&gt;")
        .replace('"', "&quot;")
    )


def toast(title: str, message: str) -> bool:
    """Windows bildirim merkezine toast gönderir. Başarılıysa True."""

    if os.name != "nt":
        return False

    script = _SCRIPT.format(
        title=_xml_escape(title)[:120], message=_xml_escape(message)[:240]
    )
    path = Path(DATA_DIR) / "notify.ps1"
    try:
        path.parent.mkdir(parents=True, exist_ok=True)
        # BOM: Windows PowerShell 5.1 Türkçe karakterleri doğru okusun.
        path.write_text(script, encoding="utf-8-sig")
        completed = subprocess.run(
            [
                "powershell.exe",
                "-NoProfile",
                "-NonInteractive",
                "-WindowStyle",
                "Hidden",
                "-ExecutionPolicy",
                "Bypass",
                "-File",
                str(path),
            ],
            capture_output=True,
            text=True,
            timeout=20,
            creationflags=_CREATE_NO_WINDOW,
        )
        return completed.returncode == 0
    except Exception:
        return False
