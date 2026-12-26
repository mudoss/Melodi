#!/usr/bin/env python3
"""Melodi — Spotify playlist indirici (masaüstü uygulaması).

Kendi penceresinde açılır. Tarayıcı, WebView veya sunucu kullanmaz.
Tek exe olarak taşınabilir.

Çalıştır:  python app.py
"""

from __future__ import annotations

import os
import platform
import subprocess
import sys
import threading
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
from typing import Any, Dict, List, Optional

import requests
from PySide6.QtCore import QLocale, QObject, QPoint, QRect, QSize, Qt, QTimer, QUrl, Signal, Slot
from PySide6.QtGui import (
    QBrush,
    QColor,
    QDesktopServices,
    QIcon,
    QImage,
    QPainter,
    QPainterPath,
    QPixmap,
)
from PySide6.QtWidgets import (
    QApplication,
    QCheckBox,
    QComboBox,
    QFileDialog,
    QFrame,
    QGraphicsBlurEffect,
    QHBoxLayout,
    QLabel,
    QLineEdit,
    QMainWindow,
    QProgressBar,
    QPushButton,
    QScrollArea,
    QStackedWidget,
    QSystemTrayIcon,
    QVBoxLayout,
    QWidget,
)

from server import silence
from server import spotify_api as sp
from server.config import COLUMN_KEYS, DATA_DIR, QUALITIES, load_config, save_config
from server.jobs import Job, manager, check_all, hot_update, update_status

if getattr(sys, "frozen", False):
    BASE_DIR = Path(getattr(sys, "_MEIPASS", Path(sys.executable).parent))
else:
    BASE_DIR = Path(__file__).resolve().parent

APP_TITLE = "Melodi"
SIDEBAR_WIDTH = 236

_STATUS_TR = {"queued":"Sırada","active":"İndiriliyor","done":"İndirildi","skipped":"Zaten vardı","error":"İndirilemedi","cancelled":"İptal edildi","not_selected":"—"}
_STATUS_EN = {"queued":"Queued","active":"Downloading","done":"Downloaded","skipped":"Already had","error":"Could not download","cancelled":"Cancelled","not_selected":"—"}
STATUS_TEXT = _STATUS_TR
BADGE_STYLE = {
    "active": "color: #CFE9FF; background: rgba(56, 152, 255, 0.16); border: 1px solid rgba(56, 152, 255, 0.3);",
    "done": "color: #A8FFC4; background: rgba(30, 215, 96, 0.14); border: 1px solid rgba(30, 215, 96, 0.26);",
    "skipped": "color: #A8FFC4; background: rgba(30, 215, 96, 0.14); border: 1px solid rgba(30, 215, 96, 0.26);",
    "error": "color: #FFC2C8; background: rgba(255, 93, 108, 0.14); border: 1px solid rgba(255, 93, 108, 0.28);",
    "cancelled": "color: #8A97A9; background: rgba(255, 255, 255, 0.06); border: 1px solid #232A33;",
}
_JOB_TR = {"queued":"Sırada","running":"İndiriliyor","done":"Tamamlandı","cancelled":"İptal edildi","error":"Hata"}
_JOB_EN = {"queued":"Queued","running":"Downloading","done":"Completed","cancelled":"Cancelled","error":"Error"}
JOB_TITLES = _JOB_TR

_SYS_THEME = "win11"
_SYS_DARK = True
_ACCENT_HEX = "#1ED760"
_ON_ACCENT_HEX = "#04110A"
_TICK_BG_HEX = "#121821"
_SYSTEM_PALETTES = {
    ("win11", True): {"bg":"#0B0D10","sidebar":"#090B0E","card":"#0F1318","border":"#1B222B","row_hover":"#1F2226","input":"#12161D","btn":"#141A21","btn_hover":"#1A2230","ctrl_border":"#232A33","text":"#E6EDF3","muted":"#8A97A9","dim":"#5C6875","thumb_bg":"#121821","row_meta":"#66707D","icon_dim":"#2E3947","chk_border":"#38424F","progress_bg":"#161B22","sel_bg":"#1B2530","nav_text":"#9AA7B6","disabled_text":"#55606D"},
    ("win10", True): {"bg":"#0F0F0F","sidebar":"#0C0C0C","card":"#111111","border":"#2D2D2D","row_hover":"#262626","input":"#1F1F1F","btn":"#1F1F1F","btn_hover":"#2D2D2D","ctrl_border":"#3F3F3F","text":"#E6EDF3","muted":"#A6A6A6","dim":"#767676","thumb_bg":"#1F1F1F","row_meta":"#8A8A8A","icon_dim":"#5C5C5C","chk_border":"#5C5C5C","progress_bg":"#2D2D2D","sel_bg":"#2D2D2D","nav_text":"#A6A6A6","disabled_text":"#767676"},
    ("win11", False): {"bg":"#F3F3F3","sidebar":"#EEF0F2","card":"#FFFFFF","border":"#D8DCE1","row_hover":"#ECEEF0","input":"#FFFFFF","btn":"#FBFBFB","btn_hover":"#EFF1F3","ctrl_border":"#C9CFD6","text":"#1B1F24","muted":"#5A636D","dim":"#7A838E","thumb_bg":"#EDF0F3","row_meta":"#6B7480","icon_dim":"#9AA3AD","chk_border":"#8A939E","progress_bg":"#E3E7EB","sel_bg":"#E8EEF4","nav_text":"#4A545E","disabled_text":"#9AA3AD"},
    ("win10", False): {"bg":"#F2F2F2","sidebar":"#EDEDED","card":"#FFFFFF","border":"#D9D9D9","row_hover":"#ECECEC","input":"#FFFFFF","btn":"#F7F7F7","btn_hover":"#E5E5E5","ctrl_border":"#CCCCCC","text":"#1B1B1B","muted":"#595959","dim":"#767676","thumb_bg":"#EDEDED","row_meta":"#595959","icon_dim":"#8A8A8A","chk_border":"#767676","progress_bg":"#E5E5E5","sel_bg":"#E5E5E5","nav_text":"#404040","disabled_text":"#A6A6A6"},
}

def _winreg_value(path, name):
    if platform.system() != "Windows":
        return None
    try:
        import winreg
        with winreg.OpenKey(winreg.HKEY_CURRENT_USER, path) as key:
            value, _ = winreg.QueryValueEx(key, name)
            return value
    except Exception:
        return None

def _detect_language() -> str:
    override = (os.environ.get("MELODI_LANG") or "").strip().lower()
    if override:
        return "tr" if override.startswith("tr") else "en"
    names = []
    try:
        names.append(QLocale.system().name())
    except Exception:
        pass
    try:
        import locale as _locale
        names.append(_locale.getlocale()[0] or "")
    except Exception:
        pass
    names.append(os.environ.get("LANGUAGE", ""))
    names.append(os.environ.get("LANG", ""))
    for name in names:
        low = (name or "").lower()
        if low.startswith("tr"):
            return "tr"
        if low.startswith("en"):
            return "en"
    return "tr"

APP_LANG = _detect_language()

def _detect_system_theme():
    theme = (os.environ.get("MELODI_SYSTEM_THEME") or "").strip().lower()
    if theme not in ("win10", "win11"):
        if platform.system() == "Windows":
            try:
                build = int(str(platform.win32_ver()[1]).split(".")[2])
                theme = "win11" if build >= 22000 else "win10"
            except Exception:
                theme = "win11"
        else:
            theme = "win11"
    mode = (os.environ.get("MELODI_SYSTEM_MODE") or "").strip().lower()
    if mode in ("light", "dark"):
        return theme, mode == "dark"
    if platform.system() == "Windows":
        value = _winreg_value(r"Software\Microsoft\Windows\CurrentVersion\Themes\Personalize", "AppsUseLightTheme")
        if value is None:
            value = _winreg_value(r"Software\Microsoft\Windows\CurrentVersion\Themes\Personalize", "SystemUsesLightTheme")
        if value is not None:
            return theme, int(value) == 0
    try:
        app = QApplication.instance()
        if app is not None:
            try:
                val = app.styleHints().colorScheme()
                name = str(getattr(val, "name", val)).lower()
                if "light" in name:
                    return theme, False
                if "dark" in name:
                    return theme, True
            except Exception:
                pass
            return theme, app.palette().color(app.palette().Window).lightness() < 128
    except Exception:
        pass
    return theme, True

def _hex_to_rgb(value):
    value = (value or "#1ED760").lstrip("#")
    try:
        return tuple(int(value[i:i + 2], 16) for i in (0, 2, 4))
    except Exception:
        return (30, 215, 96)

def _rgb_hex(rgb):
    return "#%02X%02X%02X" % tuple(max(0, min(255, int(c))) for c in rgb)

def _mix_rgb(a, b, t):
    return tuple(round(x + (y - x) * t) for x, y in zip(a, b))

def _detect_accent() -> str:
    override = (os.environ.get("MELODI_ACCENT") or "").strip()
    if override:
        return override if override.startswith("#") else "#" + override
    value = _winreg_value(r"Software\Microsoft\Windows\DWM", "AccentColor")
    if isinstance(value, int) and value:
        r = value & 0xFF
        g = (value >> 8) & 0xFF
        b = (value >> 16) & 0xFF
        if (r, g, b) != (0, 0, 0):
            return _rgb_hex((r, g, b))
    try:
        app = QApplication.instance()
        if app is not None:
            color = app.palette().color(app.palette().Highlight)
            if color.isValid():
                return color.name()
    except Exception:
        pass
    return "#1ED760"

def _on_accent_hex(accent):
    r, g, b = _hex_to_rgb(accent)
    lum = (0.299 * r + 0.587 * g + 0.114 * b) / 255.0
    return "#000000" if lum > 0.45 else "#FFFFFF"

def _palette(theme=None, dark=None):
    if theme is None:
        theme = _SYS_THEME
    if dark is None:
        dark = _SYS_DARK
    return _SYSTEM_PALETTES.get((theme, bool(dark)), _SYSTEM_PALETTES[("win11", True)])

_CHECK_PNG_CACHE: Dict[str, str] = {}


def _check_png(accent: str, ink: str, sharp: bool) -> str:
    """Onay kutusu için tik görselini üretir (QSS tik glifi çizmez)."""

    key = "%s_%s_%d" % (
        str(accent).strip("#").lower(),
        str(ink).strip("#").lower(),
        1 if sharp else 0,
    )
    cached = _CHECK_PNG_CACHE.get(key)
    if cached:
        return cached
    if QApplication.instance() is None:
        return ""
    try:
        DATA_DIR.mkdir(parents=True, exist_ok=True)
        path = DATA_DIR / ("check_%s.png" % key)
        path2 = DATA_DIR / ("check_%s@2x.png" % key)
        for scale, target in ((1, path), (2, path2)):
            side = 17 * scale
            pix = QPixmap(side, side)
            pix.fill(Qt.GlobalColor.transparent)
            painter = QPainter(pix)
            painter.setRenderHint(QPainter.RenderHint.Antialiasing, True)
            pen = painter.pen()
            pen.setColor(QColor(ink))
            pen.setWidthF(2.0 * scale)
            pen.setCapStyle(Qt.PenCapStyle.RoundCap)
            pen.setJoinStyle(Qt.PenJoinStyle.RoundJoin)
            painter.setPen(pen)
            shape = QPainterPath()
            shape.moveTo(4.6 * scale, 8.9 * scale)
            shape.lineTo(7.4 * scale, 11.7 * scale)
            shape.lineTo(12.6 * scale, 5.4 * scale)
            painter.drawPath(shape)
            painter.end()
            pix.save(str(target), "PNG")
        _CHECK_PNG_CACHE[key] = str(path).replace("\\", "/")
        return _CHECK_PNG_CACHE[key]
    except Exception:
        return ""


def _make_style(theme=None, dark=None, accent=None):
    if theme is None:
        theme, sys_dark = _detect_system_theme()
        if dark is None:
            dark = sys_dark
    else:
        sys_theme, sys_dark = _detect_system_theme()
        if dark is None:
            dark = sys_dark if theme == sys_theme else True
    t = _palette(theme, dark)
    if accent is None:
        accent = _detect_accent()
    accent_rgb = _hex_to_rgb(accent)
    acc = _rgb_hex(accent_rgb)
    on_acc = _on_accent_hex(acc)
    if dark:
        acc_hover = _rgb_hex(_mix_rgb(accent_rgb, (255, 255, 255), 0.18))
        acc_text = _rgb_hex(_mix_rgb(accent_rgb, (255, 255, 255), 0.55))
        acc_dis_bg = _rgb_hex(_mix_rgb(accent_rgb, (0, 0, 0), 0.68))
        acc_dis_tx = _rgb_hex(_mix_rgb(accent_rgb, (255, 255, 255), 0.25))
    else:
        acc_hover = _rgb_hex(_mix_rgb(accent_rgb, (0, 0, 0), 0.12))
        acc_text = _rgb_hex(_mix_rgb(accent_rgb, (0, 0, 0), 0.22))
        acc_dis_bg = _rgb_hex(_mix_rgb(accent_rgb, (255, 255, 255), 0.62))
        acc_dis_tx = _rgb_hex(_mix_rgb(accent_rgb, (255, 255, 255), 0.35))
    # Windows 10 = keskin köşeler, Windows 11 = yumuşak köşeler.
    sharp = (theme == "win10")
    R = {
        "pill": 0 if sharp else 999,
        "card": 0 if sharp else 16,
        "row": 0 if sharp else 12,
        "btn": 0 if sharp else 10,
        "cover": 0 if sharp else 14,
        "thumb": 0 if sharp else 10,
        "small": 0 if sharp else 6,
    }
    css = _STYLE_TEMPLATE
    for k, v in R.items():
        css = css.replace("{%s}" % k, str(v))
    # Satır vurgusu: vurgu rengi yok, nötr ve daha açık gri.
    css = css.replace("{rowhover}", t.get("row_hover", "#1F2226"))
    replacements = [
        ("#0B0D10", t["bg"]), ("#090B0E", t["sidebar"]), ("#161C24", t["border"]),
        ("#0F1318", t["card"]), ("#1B222B", t["border"]), ("#E6EDF3", t["text"]),
        ("#74808F", t["muted"]), ("#8A97A9", t["muted"]), ("#5C6875", t["dim"]),
        ("#12161D", t["input"]), ("#121821", t["thumb_bg"]),
        ("#141A21", t["btn"]), ("#1A2230", t["btn_hover"]), ("#232A33", t["ctrl_border"]),
        ("#A8FFC4", acc_text), ("#66707D", t["row_meta"]), ("#2E3947", t["icon_dim"]),
        ("#38424F", t["chk_border"]), ("#161B22", t["progress_bg"]),
        ("#1B2530", t["sel_bg"]), ("#9AA7B6", t["nav_text"]),
        ("#55606D", t["disabled_text"]), ("#C7FFDA", acc_text),
        ("#1ED760", acc), ("#38E279", acc_hover), ("#04110A", on_acc),
        ("#17422A", acc_dis_bg), ("#6E8C78", acc_dis_tx),
        ("30, 215, 96", "%d, %d, %d" % accent_rgb),
        ("30,215,96", "%d,%d,%d" % accent_rgb),
    ]
    for a, b in replacements:
        if a.lower() != b.lower():
            css = css.replace(a, b)
            css = css.replace(a.lower(), b)
    css = css.replace("{checkimg}", _check_png(acc, on_acc, sharp))
    return css

_STYLE_TEMPLATE = """QMainWindow, QWidget { background: #0B0D10; color: #E6EDF3; font-size: 13px; }
QWidget#sidebar { background: #090B0E; border-right: 1px solid #161C24; }
QLabel { background: transparent; }
QLabel#brandName { font-size: 17px; font-weight: 700; }
QLabel#brandSub { color: #74808F; font-size: 11px; }
QLabel#title { font-size: 26px; font-weight: 700; }
QLabel#sub { color: #8A97A9; font-size: 13px; }
QLabel#h2 { font-size: 20px; font-weight: 700; }
QLabel#muted { color: #8A97A9; }
QLabel#dim { color: #5C6875; }
QLabel#chip {
    color: #A8FFC4; background: rgba(30, 215, 96, 0.12);
    border: 1px solid rgba(30, 215, 96, 0.24); border-radius: {pill}px;
    padding: 3px 10px; font-size: 11px; font-weight: 700; letter-spacing: 0.6px;
}
QFrame#card { background: #0F1318; border: 1px solid #1B222B; border-radius: {card}px; }
QFrame#linkCard { background: #0F1318; border: 1px solid #1B222B; border-radius: {card}px; }
QFrame#row { background: transparent; border: none; border-radius: {row}px; }
QFrame#row:hover { background: {rowhover}; }
/* Alt alanlar saydam: koyu kutu görünmesin. */
QWidget#nameCell, QWidget#rowsHost, QWidget#scrollViewport, QWidget#failedLine {
    background: transparent;
}
QLabel#thumb {
    background: #121821; border-radius: {btn}px; color: #2E3947; font-size: 16px;
}
QLabel#rowName { font-size: 14px; font-weight: 500; }
QLabel#rowMeta { color: #66707D; font-size: 12px; }
QLabel#rowNum { color: #5C6875; font-size: 11px; }
QLabel#rowDur { color: #74808F; font-size: 12px; }
QLabel#badge { font-size: 11px; font-weight: 600; background: transparent; border: none; padding: 0px; }
QLabel#badge[state="queued"] { color: #F5C518; }
QLabel#badge[state="not_selected"] { color: #5C6875; }
QLabel#badge[state="active"] { color: #4FC3FF; }
QLabel#badge[state="done"], QLabel#badge[state="skipped"] { color: #22C55E; }
QLabel#badge[state="error"] { color: #FF5D6C; }
QLabel#badge[state="cancelled"] { color: #8A97A9; }
QWidget#colHeader { background: transparent; border-bottom: 1px solid #1B222B; }
QLabel#colHeaderCell { color: #74808F; font-size: 11px; font-weight: 700; padding: 4px 2px; }
QLabel#colHeaderCell:hover { color: #E6EDF3; }
QPushButton#gearBtn { background: transparent; border: none; padding: 4px; }
QPushButton#gearBtn:hover { background: rgba(255, 255, 255, 0.06); border-radius: {small}px; }
QPushButton#gearBtn[active="true"] { background: rgba(30, 215, 96, 0.14); border-radius: {small}px; }
QFrame#failedCard { background: #161013; border: 1px solid #4A2730; border-radius: {card}px; }
QFrame#toast { background: #141A21; border: 1px solid #232A33; border-radius: {btn}px; }
QFrame#toast[kind="error"] { border-color: rgba(255, 93, 108, 0.45); }
QFrame#toast[kind="success"] { border-color: rgba(30, 215, 96, 0.45); }
QLabel#toastText { color: #E6EDF3; font-size: 13px; padding: 2px; }
QFrame#sidebarActive { background: rgba(30, 215, 96, 0.14); border-radius: {row}px; }
QPushButton {
    background: #141A21; border: 1px solid #232A33; border-radius: {btn}px;
    padding: 8px 14px; color: #E6EDF3;
}
QPushButton:hover { background: #1A2230; }
QPushButton[selected="true"] { background: rgba(30, 215, 96, 0.18); border-color: rgba(30, 215, 96, 0.55); color: #C7FFDA; font-weight: 700; }
QPushButton:disabled { color: #55606D; }
QPushButton#accent { border-radius: {btn}px;
    background: #1ED760; border: none; color: #04110A; font-weight: 700; padding: 10px 22px;
}
QPushButton#accent:hover { background: #38E279; }
QPushButton#accent:disabled { background: #17422A; color: #6E8C78; }
QPushButton#nav {
    text-align: left; padding: 10px 14px; border: 1px solid transparent;
    background: transparent; color: #9AA7B6; font-size: 14px;
}
QPushButton#nav:hover { background: rgba(255, 255, 255, 0.05); color: #E6EDF3; }
QPushButton#nav[active="true"] {
    background: rgba(30, 215, 96, 0.14); color: #C7FFDA; border-radius: {row}px;
}
QLineEdit, QComboBox {
    background: #12161D; border: 1px solid #232A33; border-radius: {btn}px;
    padding: 8px 10px; color: #E6EDF3;
    selection-background-color: #1ED760; selection-color: #04110A;
}
QComboBox { padding-right: 32px; }
/* Ok alanı çerçevenin üstüne boyanmasın: yuvarlak köşe kesik görünmesin. */
QComboBox::drop-down {
    border: none; background: transparent;
    width: 26px; subcontrol-origin: padding; subcontrol-position: center right;
}
QLineEdit:focus, QComboBox:focus { border-color: rgba(30, 215, 96, 0.55); }
QLineEdit#linkInput { background: transparent; border: none; font-size: 14px; }
QComboBox QAbstractItemView {
    background: #12161D; border: 1px solid #232A33;
    selection-background-color: #1B2530; selection-color: #E6EDF3;
}
QCheckBox { spacing: 10px; }
QCheckBox::indicator {
    width: 17px; height: 17px; border-radius: {small}px;
    border: 1.5px solid #38424F; background: transparent;
}
QCheckBox::indicator:hover { border-color: rgba(30, 215, 96, 0.55); }
QCheckBox::indicator:checked {
    background: #1ED760; border-color: #1ED760;
    image: url("{checkimg}");
}
QProgressBar {
    background: #161B22; border: none; border-radius: {small}px;
    height: 8px; color: transparent;
}
QProgressBar::chunk { background: #1ED760; border-radius: {small}px; }
QWidget#loadingOverlay { background: rgba(4, 6, 9, 150); }
QFrame#loadingCard {
    background: #0F1318; border: 1px solid #1B222B; border-radius: {card}px;
}
QLabel#loadingText { color: #E6EDF3; font-size: 14px; font-weight: 600; }
QLabel#loadingSub { color: #8A97A9; font-size: 12px; }
QLabel#loadingWarn { color: #5C6875; font-size: 12px; }
/* Ayar sayfası kaydırılır: pencere kısalınca yazılar kesilmesin. */
QScrollArea#pageScroll, QWidget#pageViewport, QWidget#settingsPage {
    background: transparent;
}
QProgressBar#loadingBar {
    background: #161B22; border: none; border-radius: {small}px;
    height: 6px; color: transparent;
}
QProgressBar#loadingBar::chunk { background: #1ED760; border-radius: {small}px; }
QScrollArea { border: none; background: transparent; }
QScrollBar:vertical { background: transparent; width: 10px; margin: 2px; }
QScrollBar::handle:vertical { background: #232A33; border-radius: {small}px; min-height: 24px; }
QScrollBar::add-line:vertical, QScrollBar::sub-line:vertical { height: 0; }
QScrollBar:horizontal { height: 0; }"""

STYLE = _make_style()


def _redirect_streams() -> None:
    """Pencereli exe'de konsol yoktur; çıktıyı log dosyasına yazar."""

    if sys.stdout is not None and sys.stderr is not None:
        return

    path = DATA_DIR / "melodi.log"
    try:
        path.parent.mkdir(parents=True, exist_ok=True)
        if path.exists() and path.stat().st_size > 1_000_000:
            os.replace(path, path.with_name(path.name + ".1"))
        handle = open(path, "a", encoding="utf-8", buffering=1)
    except OSError:
        return

    if sys.stdout is None:
        sys.stdout = handle
    if sys.stderr is None:
        sys.stderr = handle


def _system_titlebar(window: QMainWindow) -> None:
    """Windows baslik cubugunu sistem temasina uydurur."""
    if platform.system() != "Windows":
        return
    try:
        import ctypes
        _, dark = _detect_system_theme()
        hwnd = int(window.winId())
        value = ctypes.c_int(1 if dark else 0)
        for attribute in (20, 19):
            ctypes.windll.dwmapi.DwmSetWindowAttribute(hwnd, attribute, ctypes.byref(value), ctypes.sizeof(value))
        r, g, b = _hex_to_rgb(_palette(dark=dark)["border"])
        border = ctypes.c_int((b << 16) | (g << 8) | r)
        ctypes.windll.dwmapi.DwmSetWindowAttribute(hwnd, 34, ctypes.byref(border), ctypes.sizeof(border))
    except Exception:
        pass

_dark_titlebar = _system_titlebar


def _icon_path() -> Optional[Path]:
    for name in ("icon.ico", "icon.png"):
        path = BASE_DIR / name
        if path.exists():
            return path
    return None


def _app_icon() -> QIcon:
    """Simge dosyasını okur; dosya yoksa yeşil nota simgesi çizer."""

    path = _icon_path()
    if path is not None:
        icon = QIcon(str(path))
        if not icon.isNull():
            return icon

    pixmap = QPixmap(256, 256)
    pixmap.fill(Qt.GlobalColor.transparent)
    painter = QPainter(pixmap)
    painter.setRenderHint(QPainter.RenderHint.Antialiasing)
    painter.setBrush(QColor(_detect_accent()))
    painter.setPen(Qt.PenStyle.NoPen)
    painter.drawRoundedRect(0, 0, 256, 256, 58, 58)
    painter.setPen(QColor(_on_accent_hex(_detect_accent())))
    font = painter.font()
    font.setPixelSize(150)
    font.setBold(True)
    painter.setFont(font)
    painter.drawText(pixmap.rect(), Qt.AlignmentFlag.AlignCenter, "♪")
    painter.end()
    return QIcon(pixmap)


def _set_app_id() -> None:
    """Windows görev çubuğunda uygulama simgesi ayrı görünsün."""

    if platform.system() != "Windows":
        return
    try:
        import ctypes

        ctypes.windll.shell32.SetCurrentProcessExplicitAppUserModelID(  # type: ignore[attr-defined]
            "Melodi.SpotifyIndirici.1"
        )
    except Exception:
        pass


def _rounded(pixmap: QPixmap, size: int, radius: int) -> QPixmap:
    """Görseli kareye kırpar ve köşelerini yuvarlar."""

    scaled = pixmap.scaled(
        QSize(size, size),
        Qt.AspectRatioMode.KeepAspectRatioByExpanding,
        Qt.TransformationMode.SmoothTransformation,
    )
    x = max(0, (scaled.width() - size) // 2)
    y = max(0, (scaled.height() - size) // 2)
    cropped = scaled.copy(x, y, size, size)

    result = QPixmap(size, size)
    result.fill(Qt.GlobalColor.transparent)
    painter = QPainter(result)
    painter.setRenderHint(QPainter.RenderHint.Antialiasing)
    path = QPainterPath()
    path.addRoundedRect(0, 0, size, size, radius, radius)
    painter.setClipPath(path)
    painter.drawPixmap(0, 0, cropped)
    painter.end()
    return result


def _open_folder(path: Path) -> str:
    """Klasörü dosya yöneticisinde açar; hata metni döndürür."""

    try:
        path.mkdir(parents=True, exist_ok=True)
    except OSError as exc:
        return f"Klasör oluşturulamadı: {exc}"

    system = platform.system()
    try:
        if system == "Windows":
            os.startfile(str(path))  # type: ignore[attr-defined]
        elif system == "Darwin":
            subprocess.Popen(["open", str(path)])
        else:
            subprocess.Popen(["xdg-open", str(path)])
    except Exception as exc:
        return f"Klasör açılamadı: {exc}"
    return ""


def _fmt_total(seconds: int) -> str:
    minutes = max(1, round((seconds or 0) / 60))
    hours, minutes = divmod(minutes, 60)
    if APP_LANG == "en":
        return f"{hours}h {minutes}m" if hours else f"{minutes} min"
    return f"{hours} sa {minutes} dk" if hours else f"{minutes} dk"


def _fmt_clock(seconds: int) -> str:
    total = max(0, int(seconds or 0))
    return f"{total // 60}:{total % 60:02d}"


class Resolver(QObject):
    """Listeyi arka planda çözer; pencere donmasın."""

    done = Signal(object, object, object, object)  # payload, songs, kapak görseli, jeton
    failed = Signal(object, object)  # mesaj, jeton

    _token = 0
    _token_lock = threading.Lock()

    def start(self, url: str) -> None:
        with self._token_lock:
            self._token += 1
            token = self._token
        threading.Thread(target=self._work, args=(url, token), daemon=True).start()

    def _work(self, url: str, token: int = 0) -> None:
        try:
            payload, songs = sp.resolve(url)
        except sp.ResolveError as exc:
            self.failed.emit(str(exc), token)
            return
        except Exception as exc:
            self.failed.emit(f"Spotify verisi alınamadı: {exc}", token)
            return

        cover = b""
        if payload.get("cover"):
            try:
                response = requests.get(payload["cover"], timeout=10)
                if response.ok:
                    cover = response.content
            except requests.RequestException:
                cover = b""

        self.done.emit(payload, songs, cover, token)


class CoverLoader(QObject):
    """Şarkı kapaklarını arka planda indirir (önbellekli)."""

    loaded = Signal(str, bytes)

    def __init__(self, parent: Optional[QObject] = None) -> None:
        super().__init__(parent)
        self.pool = ThreadPoolExecutor(max_workers=6, thread_name_prefix="melodi-cover")
        self.pending: set = set()

    def request(self, url: str) -> None:
        if not url or url in self.pending:
            return
        self.pending.add(url)
        self.pool.submit(self._work, url)

    def _work(self, url: str) -> None:
        data = b""
        try:
            response = requests.get(url, timeout=10)
            if response.ok:
                data = response.content
        except requests.RequestException:
            data = b""
        finally:
            self.pending.discard(url)
        self.loaded.emit(url, data)


class TickBox(QWidget):
    """Kendi çizilen seçim kutusu: kesilmez, seçili olunca içinde tik görünür."""

    toggled = Signal(bool)
    SIZE = 20

    def __init__(self, parent: Optional[QWidget] = None) -> None:
        super().__init__(parent)
        self._checked = False
        self.setFixedSize(28, 28)
        self.setCursor(Qt.CursorShape.PointingHandCursor)
        self.setFocusPolicy(Qt.FocusPolicy.StrongFocus)

    def isChecked(self) -> bool:
        return self._checked

    def setChecked(self, value: bool) -> None:
        value = bool(value)
        if value == self._checked:
            return
        self._checked = value
        self.update()
        if not self.signalsBlocked():
            self.toggled.emit(value)

    def mousePressEvent(self, event) -> None:  # type: ignore[no-untyped-def]
        self.setChecked(not self._checked)
        super().mousePressEvent(event)

    def keyPressEvent(self, event) -> None:  # type: ignore[no-untyped-def]
        if event.key() in (Qt.Key.Key_Space, Qt.Key.Key_Return, Qt.Key.Key_Enter):
            self.setChecked(not self._checked)
            event.accept()
            return
        super().keyPressEvent(event)

    def paintEvent(self, event) -> None:  # type: ignore[no-untyped-def]
        painter = QPainter(self)
        painter.setRenderHint(QPainter.RenderHint.Antialiasing)
        x = (self.width() - self.SIZE) // 2
        y = (self.height() - self.SIZE) // 2
        size = self.SIZE
        radius = 0 if getattr(self, '_sharp', False) else 6
        if self._checked:
            acc = QColor(getattr(self, "_accent", _ACCENT_HEX) or _ACCENT_HEX)
            painter.setBrush(acc)
            painter.setPen(acc)
            painter.drawRoundedRect(x, y, size, size, radius, radius)
            # Tik: koyu renk, kalın çizgi.
            pen = painter.pen()
            pen.setColor(QColor(getattr(self, "_on_accent", _ON_ACCENT_HEX) or _ON_ACCENT_HEX))
            pen.setWidth(3)
            pen.setCapStyle(Qt.PenCapStyle.RoundCap)
            pen.setJoinStyle(Qt.PenJoinStyle.RoundJoin)
            painter.setPen(pen)
            path = QPainterPath()
            path.moveTo(x + 5, y + size // 2 + 1)
            path.lineTo(x + 9, y + size // 2 + 5)
            path.lineTo(x + size - 5, y + 5)
            painter.drawPath(path)
        else:
            pen = painter.pen()
            pen.setColor(QColor("#4A5568"))
            pen.setWidth(2)
            painter.setPen(pen)
            painter.setBrush(QColor(getattr(self, "_tick_bg", _TICK_BG_HEX) or _TICK_BG_HEX))
            painter.drawRoundedRect(x, y, size, size, radius, radius)
        painter.end()


def _gear_icon(color_hex: str) -> QIcon:
    """Şeffaf zeminli dişli simgesi çizer (metin glifine bağlı değil)."""
    pix = QPixmap(48, 48)
    pix.fill(Qt.GlobalColor.transparent)
    painter = QPainter(pix)
    painter.setRenderHint(QPainter.RenderHint.Antialiasing, True)
    painter.translate(24, 24)
    painter.setPen(Qt.PenStyle.NoPen)
    painter.setBrush(QBrush(QColor(color_hex)))
    for i in range(8):
        painter.save()
        painter.rotate(i * 45)
        painter.drawRoundedRect(-4, -21, 8, 11, 2, 2)
        painter.restore()
    painter.drawEllipse(-13, -13, 26, 26)
    painter.setCompositionMode(QPainter.CompositionMode.CompositionMode_SourceOut)
    painter.drawEllipse(-6, -6, 12, 12)
    painter.end()
    return QIcon(pix)


class ColumnHeader(QLabel):
    """Sürüklenebilir sütun başlığı: gövde sürüklenirse sütun yer değiştirir,
    sağ kenarından sürüklenirse sütun genişliği değişir."""

    _MIN_WIDTHS = {"name": 100, "number": 36, "duration": 44, "status": 60}

    def __init__(self, key: str, title: str, window: Any) -> None:
        super().__init__(title)
        self._key = key
        self._window = window
        self.setObjectName("colHeaderCell")
        self.setCursor(Qt.CursorShape.OpenHandCursor)
        self.setToolTip(window._col_title("hint") if hasattr(window, "_col_title") else "")
        self._press_global_x = 0.0
        self._start_width = 0
        self._resize_edge = False
        self._dragging = False

    def _near_right_edge(self, x: float) -> bool:
        return x >= self.width() - 7

    def mousePressEvent(self, event) -> None:
        if event.button() == Qt.MouseButton.LeftButton:
            self._press_global_x = event.globalPosition().x()
            self._start_width = self.width()
            self._resize_edge = self._near_right_edge(event.position().x())
            self._dragging = False
            if not self._resize_edge:
                self.setCursor(Qt.CursorShape.ClosedHandCursor)
            event.accept()
        else:
            super().mousePressEvent(event)

    def mouseMoveEvent(self, event) -> None:
        x = event.position().x()
        if event.buttons() & Qt.MouseButton.LeftButton and self._press_global_x:
            dx = event.globalPosition().x() - self._press_global_x
            if self._resize_edge:
                new_w = max(self._MIN_WIDTHS.get(self._key, 40), int(self._start_width + dx))
                self.setFixedWidth(new_w)
                return
            if abs(dx) > 4:
                self._dragging = True
                parent = self.parentWidget()
                if parent is not None:
                    local = parent.mapFromGlobal(event.globalPosition().toPoint())
                    self._window._column_drag_to(self._key, local.x())
                return
        self.setCursor(Qt.CursorShape.SizeHorCursor if self._near_right_edge(x) else Qt.CursorShape.OpenHandCursor)

    def mouseReleaseEvent(self, event) -> None:
        if event.button() == Qt.MouseButton.LeftButton:
            dx = event.globalPosition().x() - self._press_global_x
            was_resize = self._resize_edge
            was_drag = self._dragging
            self._press_global_x = 0.0
            self._resize_edge = False
            self._dragging = False
            self.setCursor(Qt.CursorShape.OpenHandCursor)
            if was_resize and abs(dx) > 2:
                self._window._column_resized(self._key, int(self._start_width + dx))
            elif was_drag:
                self._window._save_columns()
            event.accept()
        else:
            super().mouseReleaseEvent(event)


class SongRow(QFrame):
    """Tek şarkı satırı. Sütunlar (ad, sıra, süre, durum) bu sırada olmak
    zorunda değil; başlıktan sürüklenerek yerleri ve genişlikleri değişir.
    Seçim kutusu ve kapak her zaman solda sabit kalır."""

    def __init__(self, track: Dict[str, Any], parent: Optional[QWidget] = None) -> None:
        super().__init__(parent)
        self.setObjectName("row")
        self.track_id = str(track.get("id") or "")
        self.cover_url = str(track.get("cover") or "")
        self.cover_done = False
        self.cover_queued = False
        self.search_text = " ".join(
            [
                str(track.get("name") or ""),
                " ".join(track.get("artists") or []),
                str(track.get("album") or ""),
            ]
        ).lower()

        self._layout = QHBoxLayout(self)
        self._layout.setContentsMargins(10, 6, 10, 6)
        self._layout.setSpacing(12)

        self.check = TickBox()
        self.thumb = QLabel("♪")
        self.thumb.setObjectName("thumb")
        self.thumb.setFixedSize(44, 44)
        self.thumb.setAlignment(Qt.AlignmentFlag.AlignCenter)

        # Ad sütunu: şarkı adı + sanatçı/albüm.
        name_cell = QWidget()
        name_cell.setObjectName("nameCell")
        text = QVBoxLayout(name_cell)
        text.setContentsMargins(0, 0, 0, 0)
        text.setSpacing(1)
        name = QLabel(str(track.get("name") or "—"))
        name.setObjectName("rowName")
        meta = QLabel(
            " · ".join(
                part
                for part in (", ".join(track.get("artists") or []), track.get("album") or "")
                if part
            )
        )
        meta.setObjectName("rowMeta")
        text.addWidget(name)
        text.addWidget(meta)
        self.cell_name = name_cell

        self.cell_number = QLabel(str(track.get("number") or ""))
        self.cell_number.setObjectName("rowNum")
        self.cell_number.setAlignment(Qt.AlignmentFlag.AlignRight | Qt.AlignmentFlag.AlignVCenter)

        self.cell_duration = QLabel(_fmt_clock(track.get("duration", 0)))
        self.cell_duration.setObjectName("rowDur")
        self.cell_duration.setAlignment(Qt.AlignmentFlag.AlignRight | Qt.AlignmentFlag.AlignVCenter)

        self.status_state = "not_selected"
        self.badge = QLabel((_STATUS_EN if APP_LANG == "en" else _STATUS_TR)["not_selected"])
        self.badge.setObjectName("badge")
        self.badge.setProperty("state", "not_selected")
        self.badge.setAlignment(Qt.AlignmentFlag.AlignCenter)
        self.cell_status = self.badge

        self.cells = {
            "name": self.cell_name,
            "number": self.cell_number,
            "duration": self.cell_duration,
            "status": self.cell_status,
        }
        self.apply_columns(["name", "number", "duration", "status"],
                           {"number": 48, "duration": 60, "status": 120})

    def apply_columns(self, order, widths) -> None:
        layout = self._layout
        for widget in (self.check, self.thumb, self.cell_name,
                       self.cell_number, self.cell_duration, self.badge):
            layout.removeWidget(widget)
        layout.addWidget(self.check, 0, Qt.AlignmentFlag.AlignVCenter)
        layout.addWidget(self.thumb)
        for key in order:
            widget = self.cells.get(key)
            if widget is None:
                continue
            if key == "name":
                w = int(widths.get("name") or 0)
                if w > 0:
                    widget.setFixedWidth(w)
                    layout.addWidget(widget, 0)
                else:
                    widget.setMinimumWidth(80)
                    widget.setMaximumWidth(16777215)
                    layout.addWidget(widget, 1)
            else:
                default = {"number": 48, "duration": 60, "status": 120}[key]
                widget.setFixedWidth(max(28, int(widths.get(key) or default)))
                layout.addWidget(widget, 0)

    def set_cover(self, pixmap: QPixmap) -> None:
        self.cover_done = True
        self.thumb.setText("")
        self.thumb.setPixmap(pixmap)

    def set_status(self, state: str, error: Optional[str] = None) -> None:
        texts = _STATUS_EN if APP_LANG == "en" else _STATUS_TR
        if not state or state not in texts:
            state = "not_selected"
        self.status_state = state
        self.badge.setText(texts.get(state) or texts.get("not_selected", ""))
        self.badge.setProperty("state", state)
        self.badge.style().unpolish(self.badge)
        self.badge.style().polish(self.badge)
        self.badge.setToolTip(error or "")



class MainWindow(QMainWindow):
    """Ana pencere: sol menü ve iki görünüm."""

    job_ready = Signal(object)
    job_failed = Signal(str)
    update_progress = Signal(str)
    update_done = Signal(object, object)
    tray_message = Signal(str, str)  # bildirim yedeği (Windows dışı/başarısız)

    def __init__(self) -> None:
        super().__init__()
        self.config = load_config()
        self.payload: Optional[Dict[str, Any]] = None
        self.songs: List[Any] = []
        self.rows: Dict[str, SongRow] = {}
        self.job: Optional[Job] = None
        self.job_url = ""
        self.job_folder = ""
        self.busy = False
        self._cancel_requested = False
        self.queue: List[Dict[str, Any]] = []
        self._tray: Optional[QSystemTrayIcon] = None
        self.failed_items: List[Dict[str, Any]] = []
        self._row_token = 0
        self._pending_tracks: List[Dict[str, Any]] = []
        self._total_tracks = 0
        self.col_order: List[str] = [k for k in self.config.get("column_order") or [] if k in COLUMN_KEYS]
        for _k in COLUMN_KEYS:
            if _k not in self.col_order:
                self.col_order.append(_k)
        _w = self.config.get("column_widths") or {}
        self.col_widths: Dict[str, int] = {}
        for _k in ("number", "duration", "status"):
            try:
                self.col_widths[_k] = int(_w.get(_k) or 0) or {"number": 48, "duration": 60, "status": 120}[_k]
            except (TypeError, ValueError):
                self.col_widths[_k] = {"number": 48, "duration": 60, "status": 120}[_k]
        try:
            _nw = int(_w.get("name") or 0)
        except (TypeError, ValueError):
            _nw = 0
        if _nw > 0:
            self.col_widths["name"] = _nw
        self.col_cells: Dict[str, ColumnHeader] = {}

        self.setWindowTitle(APP_TITLE)
        self._updating = False
        self.resize(1220, 860)
        self.setMinimumSize(980, 660)
        self.setWindowIcon(_app_icon())

        central = QWidget()
        self.setCentralWidget(central)
        layout = QHBoxLayout(central)
        layout.setContentsMargins(0, 0, 0, 0)
        layout.setSpacing(0)
        layout.addWidget(self._build_sidebar())

        self.stack = QStackedWidget()
        self.stack.addWidget(self._build_download_view())
        self.stack.addWidget(self._wrap_page(self._build_settings_view()))
        layout.addWidget(self.stack, 1)

        self.timer = QTimer(self)
        self.timer.timeout.connect(self._poll)
        self.timer.start(600)

        self.resolver = Resolver(self)
        self.resolver.done.connect(self._on_resolved)
        self.resolver.failed.connect(self._on_resolve_failed)
        self._resolve_seq = 0
        self.job_ready.connect(self._on_job_ready)
        self.job_failed.connect(self._on_job_failed)
        self.update_progress.connect(self._show_update_progress)
        self.update_done.connect(self._on_update_done)
        self.tray_message.connect(self._tray_notify)

        self.cover_cache: Dict[str, QPixmap] = {}
        self.cover_waiting: Dict[str, List[SongRow]] = {}
        self.cover_loader = CoverLoader(self)
        self.cover_loader.loaded.connect(self._on_cover_loaded)

        self.toast_host = QWidget(self)
        self.toast_host.setAttribute(Qt.WidgetAttribute.WA_TransparentForMouseEvents)
        self.toast_layout = QVBoxLayout(self.toast_host)
        self.toast_layout.setContentsMargins(0, 0, 0, 0)
        self.toast_layout.setSpacing(8)
        self.toast_host.hide()

        # Analiz sırasında pencere bulanıklaşır ve ilerleme animasyonu görünür.
        self._blur = QGraphicsBlurEffect(self)
        self._blur.setBlurRadius(6)
        self._blur.setEnabled(False)
        central.setGraphicsEffect(self._blur)
        self._build_loading_overlay()

        threading.Thread(target=sp.warmup, name="melodi-warmup", daemon=True).start()
        self._apply_language()
        self._apply_theme()

    # --- sol menü ---------------------------------------------------------

    def _build_sidebar(self) -> QWidget:
        bar = QWidget()
        bar.setObjectName("sidebar")
        bar.setFixedWidth(SIDEBAR_WIDTH)
        layout = QVBoxLayout(bar)
        layout.setContentsMargins(18, 22, 18, 18)
        layout.setSpacing(6)

        brand = QHBoxLayout()
        brand.setSpacing(10)
        mark = QLabel("♪")
        mark.setFixedSize(34, 34)
        mark.setAlignment(Qt.AlignmentFlag.AlignCenter)
        self._brand_mark = mark
        mark.setStyleSheet(
            "background: #1ED760; color: #04110A; border-radius: 10px;"
            "font-size: 18px; font-weight: 700;"
        )
        brand.addWidget(mark)
        text = QVBoxLayout()
        text.setSpacing(0)
        name = QLabel("Melodi")
        name.setObjectName("brandName")
        sub = QLabel("Spotify indirici")
        sub.setObjectName("brandSub")
        text.addWidget(name)
        text.addWidget(sub)
        brand.addLayout(text)
        brand.addStretch(1)
        layout.addLayout(brand)
        layout.addSpacing(22)

        self.nav_download = QPushButton("  İndir")
        self.nav_download.setObjectName("nav")
        self.nav_download.setProperty("active", "true")
        self.nav_download.setCursor(Qt.CursorShape.PointingHandCursor)
        self.nav_download.clicked.connect(lambda: self._show_view(0))

        layout.addWidget(self.nav_download)
        layout.addStretch(1)

        # Ayarlar: sol altta şeffaf dişli simgesi.
        self.nav_settings = QPushButton()
        self.nav_settings.setObjectName("gearBtn")
        self.nav_settings.setProperty("active", "false")
        self.nav_settings.setFixedSize(40, 40)
        self.nav_settings.setCursor(Qt.CursorShape.PointingHandCursor)
        self.nav_settings.setToolTip("Ayarlar" if APP_LANG != "en" else "Settings")
        self.nav_settings.setAccessibleName("Ayarlar" if APP_LANG != "en" else "Settings")
        self.nav_settings.clicked.connect(lambda: self._show_view(1))
        self._sync_gear_icon()
        layout.addWidget(self.nav_settings, 0, Qt.AlignmentFlag.AlignLeft)
        return bar

    def _sync_gear_icon(self) -> None:
        try:
            btn = getattr(self, "nav_settings", None)
            if btn is None:
                return
            active = btn.property("active") == "true"
            if active:
                color = _ACCENT_HEX
            else:
                color = _palette(_SYS_THEME, _SYS_DARK)["nav_text"]
            btn.setIcon(_gear_icon(color))
            btn.setIconSize(QSize(22, 22))
        except Exception:
            pass

    def _show_view(self, index: int) -> None:
        self.stack.setCurrentIndex(index)
        for button, active in ((self.nav_download, index == 0), (self.nav_settings, index == 1)):
            button.setProperty("active", "true" if active else "false")
            button.style().unpolish(button)
            button.style().polish(button)
        self._sync_gear_icon()

    # --- indirme görünümü -------------------------------------------------

    def _build_download_view(self) -> QWidget:
        view = QWidget()
        layout = QVBoxLayout(view)
        layout.setContentsMargins(28, 26, 28, 22)
        layout.setSpacing(12)

        title = QLabel("Playlist indir")
        title.setObjectName("title")
        sub = QLabel("Spotify bağlantısını yapıştır, şarkıları seç, yüksek kalitede indir.")
        sub.setObjectName("sub")
        layout.addWidget(title)
        layout.addWidget(sub)
        layout.addSpacing(4)

        layout.addWidget(self._build_link_card())
        hint = QLabel("Playlist · Albüm · Tek şarkı · spotify.link kısa bağlantıları desteklenir.")
        hint.setObjectName("dim")
        hint.setStyleSheet("color: #4F5A67; font-size: 12px; margin-left: 4px;")
        layout.addWidget(hint)

        self.empty_card = self._build_empty_card()
        layout.addWidget(self.empty_card, 1)

        self.preview_card = self._build_preview_card()
        layout.addWidget(self.preview_card)

        self.tracks_card = self._build_tracks_card()
        layout.addWidget(self.tracks_card, 1)

        self.failed_card = self._build_failed_card()
        layout.addWidget(self.failed_card)

        self.queue_card = self._build_queue_card()
        layout.addWidget(self.queue_card)

        self.job_card = self._build_job_card()
        layout.addWidget(self.job_card)

        self.status_label = QLabel("")
        self.status_label.setObjectName("dim")
        self.status_label.setStyleSheet("color: #55606D; font-size: 12px;")
        layout.addWidget(self.status_label)
        return view

    def _build_link_card(self) -> QFrame:
        card = QFrame()
        card.setObjectName("linkCard")
        layout = QHBoxLayout(card)
        layout.setContentsMargins(14, 12, 14, 12)
        layout.setSpacing(10)

        self.url_edit = QLineEdit()
        self.url_edit.setObjectName("linkInput")
        self.url_edit.setPlaceholderText(
            "https://open.spotify.com/playlist/…  albüm veya şarkı bağlantısı da olur"
        )
        self.url_edit.returnPressed.connect(self._analyze)
        layout.addWidget(self.url_edit, 1)

        self.analyze_btn = QPushButton("Analiz Et")
        self.analyze_btn.setObjectName("accent")
        self.analyze_btn.clicked.connect(self._analyze)
        layout.addWidget(self.analyze_btn)
        return card

    def _build_empty_card(self) -> QFrame:
        card = QFrame()
        card.setObjectName("card")
        layout = QVBoxLayout(card)
        layout.setContentsMargins(26, 40, 26, 40)
        layout.setSpacing(10)
        layout.addStretch(1)

        icon = QLabel("♫")
        self._empty_icon = icon
        icon.setFixedSize(64, 64)
        icon.setAlignment(Qt.AlignmentFlag.AlignCenter)
        icon.setStyleSheet(
            "background: #121821; border-radius: 20px; color: #2E3947; font-size: 26px;"
        )
        holder = QHBoxLayout()
        holder.addStretch(1)
        holder.addWidget(icon)
        holder.addStretch(1)
        layout.addLayout(holder)

        heading = QLabel("Henüz bir şey seçilmedi")
        heading.setObjectName("h2")
        heading.setAlignment(Qt.AlignmentFlag.AlignCenter)
        layout.addWidget(heading)

        self._step_numbers = []
        for step, text in (
            ("1", "Spotify'da playlist'i aç."),
            ("2", "Paylaş → Bağlantıyı kopyala seçeneğine dokun."),
            ("3", "Bağlantıyı yukarıdaki alana yapıştır."),
        ):
            row = QHBoxLayout()
            row.addStretch(1)
            number = QLabel(step)
            number.setFixedSize(20, 20)
            number.setAlignment(Qt.AlignmentFlag.AlignCenter)
            number.setStyleSheet(
                "background: rgba(30, 215, 96, 0.14); color: #A8FFC4;"
                "border-radius: 10px; font-size: 11px; font-weight: 700;"
            )
            label = QLabel(text)
            label.setObjectName("muted")
            self._step_numbers.append(number)
            row.addWidget(number)
            row.addWidget(label)
            row.addStretch(1)
            layout.addLayout(row)

        layout.addStretch(1)
        return card

    def _build_preview_card(self) -> QFrame:
        card = QFrame()
        card.setObjectName("card")
        card.setVisible(False)
        layout = QHBoxLayout(card)
        layout.setContentsMargins(18, 18, 18, 18)
        layout.setSpacing(18)

        self.cover = QLabel("♪")
        self.cover.setFixedSize(96, 96)
        self.cover.setAlignment(Qt.AlignmentFlag.AlignCenter)
        self.cover.setStyleSheet(
            "background: #121821; border-radius: 14px; color: #34404F; font-size: 30px;"
        )
        layout.addWidget(self.cover)

        info = QVBoxLayout()
        info.setSpacing(4)
        chip_row = QHBoxLayout()
        self.type_chip = QLabel("PLAYLIST")
        self.type_chip.setObjectName("chip")
        chip_row.addWidget(self.type_chip)
        chip_row.addStretch(1)
        info.addLayout(chip_row)

        self.name_label = QLabel("—")
        self.name_label.setObjectName("h2")
        info.addWidget(self.name_label)

        self.meta_label = QLabel("")
        self.meta_label.setObjectName("muted")
        info.addWidget(self.meta_label)

        self.desc_label = QLabel("")
        self.desc_label.setObjectName("dim")
        self.desc_label.setStyleSheet("color: #55606D; font-size: 12px;")
        info.addWidget(self.desc_label)

        actions = QHBoxLayout()
        actions.setSpacing(8)
        select_all = QPushButton("Tümünü seç")
        select_all.clicked.connect(self._select_all)
        select_none = QPushButton("Tümünün seçimini kaldır")
        select_none.clicked.connect(self._select_none)
        self.spotify_btn = QPushButton("Spotify'da aç")
        self.spotify_btn.clicked.connect(self._open_spotify)
        actions.addWidget(select_all)
        actions.addWidget(select_none)
        actions.addWidget(self.spotify_btn)
        actions.addStretch(1)
        info.addLayout(actions)

        layout.addLayout(info, 1)
        return card

    def _col_title(self, key: str) -> str:
        if key == "hint":
            return ("Sütunu sürükleyerek yerini değiştir. Sağ kenarından sürükleyerek genişliğini değiştir."
                    if APP_LANG != "en" else
                    "Drag to move the column. Drag its right edge to resize it.")
        titles_tr = {"name": "Ad", "number": "Sıra", "duration": "Süre", "status": "Durum"}
        titles_en = {"name": "Name", "number": "No.", "duration": "Duration", "status": "Status"}
        return (titles_en if APP_LANG == "en" else titles_tr).get(key, key)

    def _build_column_header(self) -> QWidget:
        host = QWidget()
        host.setObjectName("colHeader")
        layout = QHBoxLayout(host)
        # Seçim kutusu (28) + boşluk (12) + kapak (44) + boşluk (12): başlıklar
        # şarkı satırlarındaki sütunlarla aynı yerden başlasın. Boş kutu yok.
        layout.setContentsMargins(0, 4, 10, 4)
        layout.setSpacing(12)
        self._col_layout = layout
        # "Seçilenler" sütunu: ad sütununun solunda, tiklerin üstünde durur.
        self.selected_header = QLabel("Seçilenler" if APP_LANG != "en" else "Selected")
        self.selected_header.setObjectName("colHeaderCell")
        self.selected_header.setFixedWidth(94)
        self.selected_header.setAlignment(
            Qt.AlignmentFlag.AlignLeft | Qt.AlignmentFlag.AlignVCenter
        )
        self.selected_header.setContentsMargins(10, 0, 0, 0)
        self.selected_header.setToolTip(
            "Tik ile seçtiğin şarkılar." if APP_LANG != "en" else "Songs you ticked."
        )
        layout.addWidget(self.selected_header, 0)
        aligns = {
            "name": Qt.AlignmentFlag.AlignLeft | Qt.AlignmentFlag.AlignVCenter,
            "number": Qt.AlignmentFlag.AlignRight | Qt.AlignmentFlag.AlignVCenter,
            "duration": Qt.AlignmentFlag.AlignRight | Qt.AlignmentFlag.AlignVCenter,
            "status": Qt.AlignmentFlag.AlignCenter,
        }
        for key in COLUMN_KEYS:
            cell = ColumnHeader(key, self._col_title(key), self)
            cell.setAlignment(aligns[key])
            self.col_cells[key] = cell
        self._refresh_column_header()
        return host

    def _refresh_column_header(self) -> None:
        layout = getattr(self, "_col_layout", None)
        if layout is None:
            return
        for cell in self.col_cells.values():
            layout.removeWidget(cell)
        for key in self.col_order:
            cell = self.col_cells[key]
            if key == "name":
                w = int(self.col_widths.get("name") or 0)
                if w > 0:
                    cell.setFixedWidth(w)
                    layout.addWidget(cell, 0)
                else:
                    cell.setMinimumWidth(80)
                    cell.setMaximumWidth(16777215)
                    layout.addWidget(cell, 1)
            else:
                cell.setFixedWidth(max(28, int(self.col_widths.get(key) or 48)))
                layout.addWidget(cell, 0)

    def _apply_columns(self) -> None:
        for row in list(getattr(self, "rows", {}).values()):
            try:
                row.apply_columns(self.col_order, self.col_widths)
            except Exception:
                pass
        self._refresh_column_header()

    def _save_columns(self) -> None:
        try:
            self.config = save_config({**self.config,
                                       "column_order": list(self.col_order),
                                       "column_widths": dict(self.col_widths)})
            self._apply_columns()
        except Exception:
            pass

    def _column_drag_to(self, key: str, x_in_header: int) -> None:
        if key not in self.col_order or not self.col_cells:
            return
        target = 0
        for k in self.col_order:
            cell = self.col_cells[k]
            if x_in_header >= cell.x() + cell.width() // 2:
                target = self.col_order.index(k) + 1
        target = max(0, min(len(self.col_order) - 1, target))
        current = self.col_order.index(key)
        if target == current:
            return
        self.col_order.pop(current)
        self.col_order.insert(target, key)
        self._apply_columns()

    def _column_resized(self, key: str, new_width: int) -> None:
        mins = {"name": 100, "number": 36, "duration": 44, "status": 60}
        if key == "name":
            self.col_widths["name"] = max(mins[key], int(new_width))
        elif key in mins:
            self.col_widths[key] = max(mins[key], int(new_width))
        self._save_columns()

    def _build_tracks_card(self) -> QFrame:
        card = QFrame()
        card.setObjectName("card")
        card.setVisible(False)
        layout = QVBoxLayout(card)
        layout.setContentsMargins(14, 12, 14, 8)
        layout.setSpacing(8)

        head = QHBoxLayout()
        self.count_label = QLabel("0 şarkı seçili")
        self.count_label.setStyleSheet("font-size: 13px; font-weight: 600;")
        self.total_label = QLabel("")
        self.total_label.setObjectName("dim")
        head.addWidget(self.count_label)
        head.addWidget(self.total_label)
        head.addStretch(1)

        self.filter_edit = QLineEdit()
        self.filter_edit.setPlaceholderText("Şarkı ara…")
        self.filter_edit.setFixedWidth(190)
        self.filter_edit.textChanged.connect(self._apply_filter)
        head.addWidget(self.filter_edit)

        self.quality_box = QComboBox()
        for key, value in QUALITIES.items():
            self.quality_box.addItem(value["label"], key)
        self.quality_box.setMinimumWidth(225)
        self._sync_quality()
        self.quality_box.currentIndexChanged.connect(self._quality_changed)
        head.addWidget(self.quality_box)

        self.enqueue_btn = QPushButton("Sıraya ekle")
        self.enqueue_btn.setMinimumWidth(110)
        self.enqueue_btn.setEnabled(False)
        self.enqueue_btn.setToolTip(
            "Seçili şarkıları kuyruğa ekler. Program listeleri sırayla indirir."
        )
        self.enqueue_btn.clicked.connect(self._enqueue)
        head.addWidget(self.enqueue_btn)

        self.download_btn = QPushButton("İndir")
        self.download_btn.setObjectName("accent")
        self.download_btn.setMinimumWidth(120)
        self.download_btn.setEnabled(False)
        self.download_btn.clicked.connect(self._download)
        head.addWidget(self.download_btn)
        layout.addLayout(head)
        layout.addWidget(self._build_column_header())

        self.scroll = QScrollArea()
        self.scroll.setWidgetResizable(True)
        self.scroll.setHorizontalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
        self.rows_host = QWidget()
        self.rows_host.setObjectName("rowsHost")
        self.rows_layout = QVBoxLayout(self.rows_host)
        self.rows_layout.setContentsMargins(0, 0, 0, 0)
        self.rows_layout.setSpacing(2)
        self.rows_layout.addStretch(1)
        self.scroll.viewport().setObjectName("scrollViewport")
        self.scroll.setWidget(self.rows_host)
        self.scroll.verticalScrollBar().valueChanged.connect(self._request_visible_covers)
        layout.addWidget(self.scroll, 1)
        return card

    def _build_failed_card(self) -> QFrame:
        card = QFrame()
        card.setObjectName("failedCard")
        card.setVisible(False)
        layout = QVBoxLayout(card)
        layout.setContentsMargins(16, 12, 16, 12)
        layout.setSpacing(6)

        head = QHBoxLayout()
        title = QLabel("İnmeyen şarkılar")
        title.setStyleSheet("color: #FFC2C8; font-weight: 600;")
        self.failed_count = QLabel("")
        self.failed_count.setObjectName("dim")
        head.addWidget(title)
        head.addWidget(self.failed_count)
        head.addStretch(1)
        self.retry_btn = QPushButton("İnmeyenleri tekrar dene")
        self.retry_btn.clicked.connect(self._retry_failed)
        head.addWidget(self.retry_btn)
        layout.addLayout(head)

        self.failed_box = QVBoxLayout()
        self.failed_box.setSpacing(4)
        layout.addLayout(self.failed_box)
        return card

    def _build_job_card(self) -> QFrame:
        card = QFrame()
        card.setObjectName("card")
        card.setVisible(False)
        layout = QHBoxLayout(card)
        layout.setContentsMargins(18, 14, 18, 14)
        layout.setSpacing(18)

        left = QVBoxLayout()
        left.setSpacing(2)
        self.job_title = QLabel("İndiriliyor")
        self.job_title.setStyleSheet("font-size: 14px; font-weight: 600;")
        self.job_sub = QLabel("")
        self.job_sub.setObjectName("muted")
        self.job_sub.setStyleSheet("color: #74808F; font-size: 12px;")
        left.addWidget(self.job_title)
        left.addWidget(self.job_sub)
        layout.addLayout(left, 1)

        self.progress = QProgressBar()
        self.progress.setRange(0, 100)
        self.progress.setValue(0)
        self.progress.setTextVisible(False)
        self.progress.setFixedHeight(8)
        self.progress.setFixedWidth(210)
        layout.addWidget(self.progress)

        self.job_count = QLabel("0/0")
        self.job_count.setObjectName("muted")
        self.job_count.setStyleSheet("color: #74808F; font-size: 12px;")
        layout.addWidget(self.job_count)

        self.pause_btn = QPushButton("Duraklat" if APP_LANG != "en" else "Pause")
        self.pause_btn.setToolTip(
            "Yeni şarkı almayı durdurur. Süren şarkı bitince indirme bekler."
        )
        self.pause_btn.clicked.connect(self._toggle_pause)
        layout.addWidget(self.pause_btn)

        self.cancel_btn = QPushButton("İptal")
        self.cancel_btn.clicked.connect(self._cancel)
        layout.addWidget(self.cancel_btn)

        self.open_btn = QPushButton("Klasörü aç")
        self.open_btn.clicked.connect(self._open_output)
        layout.addWidget(self.open_btn)
        return card

    def _build_queue_card(self) -> QFrame:
        card = QFrame()
        card.setObjectName("card")
        card.setVisible(False)
        layout = QHBoxLayout(card)
        layout.setContentsMargins(18, 10, 18, 10)
        layout.setSpacing(12)
        title = QLabel("Kuyruk" if APP_LANG != "en" else "Queue")
        title.setStyleSheet("font-size: 13px; font-weight: 600;")
        layout.addWidget(title)
        self.queue_label = QLabel("")
        self.queue_label.setObjectName("muted")
        layout.addWidget(self.queue_label, 1)
        clear = QPushButton("Kuyruğu temizle")
        clear.clicked.connect(self._clear_queue)
        layout.addWidget(clear)
        return card

    # --- ayarlar görünümü -------------------------------------------------

    def _wrap_page(self, page: QWidget) -> QScrollArea:
        """Uzun sayfa kaydırılır: pencere kısalınca yazılar kesilmez."""

        page.setObjectName("settingsPage")
        scroll = QScrollArea()
        scroll.setObjectName("pageScroll")
        scroll.setWidgetResizable(True)
        scroll.setFrameShape(QFrame.Shape.NoFrame)
        scroll.setHorizontalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
        scroll.viewport().setObjectName("pageViewport")
        scroll.viewport().setAutoFillBackground(False)
        scroll.setWidget(page)
        return scroll

    def _build_settings_view(self) -> QWidget:
        view = QWidget()
        layout = QVBoxLayout(view)
        layout.setContentsMargins(28, 26, 28, 22)
        layout.setSpacing(12)

        title = QLabel("Ayarlar")
        title.setObjectName("title")
        sub = QLabel("Tercihler bu bilgisayarda saklanır.")
        sub.setObjectName("sub")
        layout.addWidget(title)
        layout.addWidget(sub)
        layout.addSpacing(4)

        card = QFrame()
        card.setObjectName("card")
        inner = QVBoxLayout(card)
        inner.setContentsMargins(18, 18, 18, 18)
        inner.setSpacing(10)

        inner.addWidget(self._section("İndirme klasörü"))
        note = QLabel("Şarkılar bu klasöre, alt klasör olarak playlist adıyla kaydedilir.")
        note.setObjectName("dim")
        inner.addWidget(note)
        row = QHBoxLayout()
        self.set_output = QLineEdit(str(self.config.get("output_dir", "")))
        row.addWidget(self.set_output, 1)
        browse_output = QPushButton("Gözat")
        browse_output.clicked.connect(self._browse_output)
        row.addWidget(browse_output)
        inner.addLayout(row)

        inner.addSpacing(6)
        inner.addWidget(self._section("Varsayılan kalite"))
        quality_note = QLabel("Ses kaynağı YouTube Music'tir. Dosya seçtiğin biçime dönüştürülür.")
        quality_note.setObjectName("dim")
        inner.addWidget(quality_note)
        self.set_quality = QComboBox()
        for key, value in QUALITIES.items():
            self.set_quality.addItem(value["label"], key)
        index = self.set_quality.findData(self.config.get("quality", "mp3-320"))
        self.set_quality.setCurrentIndex(max(0, index))
        inner.addWidget(self.set_quality)

        inner.addSpacing(6)
        inner.addWidget(self._section("Bildirim"))
        self.set_notify = QCheckBox("İndirme bitince Windows bildirimi göster")
        self.set_notify.setChecked(bool(self.config.get("notify", True)))
        inner.addWidget(self.set_notify)

        inner.addSpacing(6)
        inner.addWidget(self._section("Sistem"))
        sys_note = QLabel(
            "Dil, tema ve vurgu rengi sistem ayarlarından alınır. "
            "Bilgisayarda değiştirirsen uygulama yeniden açılınca uygular."
        )
        sys_note.setObjectName("dim")
        sys_note.setWordWrap(True)
        inner.addWidget(sys_note)
        self.sys_info = QLabel("")
        self.sys_info.setObjectName("muted")
        self.sys_info.setWordWrap(True)
        inner.addWidget(self.sys_info)
        self.sys_accent_swatch = QLabel("")
        self.sys_accent_swatch.setFixedSize(22, 22)
        inner.addWidget(self.sys_accent_swatch)

        # Araç sürümleri + uygulama içinden güncelleme
        self.upd_status_label = QLabel("")
        self.upd_status_label.setObjectName("muted")
        self.upd_status_label.setWordWrap(True)
        inner.addWidget(self.upd_status_label)
        self.update_btn = QPushButton("Tümünü kontrol et ve güncelle")
        self.update_btn.setObjectName("btn")
        self.update_btn.clicked.connect(self._on_update_now)
        inner.addWidget(self.update_btn, 0, Qt.AlignmentFlag.AlignLeft)
        self._refresh_update_info()

        inner.addSpacing(6)
        inner.addWidget(self._section("Görünüm"))
        corner_note = QLabel("Windows 10 keskin köşeler kullanır. Windows 11 yumuşak köşeler kullanır. Tema açılışta sistemden gelir; buradan elle de seçebilirsin. Açık/koyu ve vurgu rengi sistemden gelir.")
        corner_note.setObjectName("dim")
        corner_note.setWordWrap(True)
        inner.addWidget(corner_note)
        theme_row = QHBoxLayout()
        self.theme_win10 = QPushButton("Windows 10")
        self.theme_win11 = QPushButton("Windows 11")
        self.theme_win10.clicked.connect(lambda: self._set_theme("win10"))
        self.theme_win11.clicked.connect(lambda: self._set_theme("win11"))
        theme_row.addWidget(self.theme_win10)
        theme_row.addWidget(self.theme_win11)
        theme_row.addStretch(1)
        inner.addLayout(theme_row)

        buttons = QHBoxLayout()
        buttons.addStretch(1)
        self.saved_note = QLabel("Kaydedildi")
        self.saved_note.setStyleSheet("color: #A8FFC4;")
        self.saved_note.setVisible(False)
        buttons.addWidget(self.saved_note)
        save = QPushButton("Ayarları kaydet")
        save.setObjectName("accent")
        save.clicked.connect(self._save_settings)
        buttons.addWidget(save)
        inner.addLayout(buttons)
        layout.addWidget(card)

        info = QFrame()
        info.setObjectName("card")
        info_layout = QVBoxLayout(info)
        info_layout.setContentsMargins(18, 16, 18, 16)
        info_layout.setSpacing(6)
        info_layout.addWidget(self._section("Nasıl çalışır?"))
        explanation = QLabel(
            "Spotify'dan yalnızca şarkı bilgisi ve kapak görseli alınır. Ses, "
            "YouTube Music üzerinden bulunup seçtiğin biçime dönüştürülür. "
            "Spotify'ın kendi ses akışı indirilmez."
        )
        explanation.setWordWrap(True)
        explanation.setObjectName("muted")
        info_layout.addWidget(explanation)
        layout.addWidget(info)
        layout.addStretch(1)
        return view

    def _section(self, text: str) -> QLabel:
        label = QLabel(text)
        label.setStyleSheet("font-size: 14px; font-weight: 600;")
        return label

    def _browse_output(self) -> None:
        path = QFileDialog.getExistingDirectory(
            self, ("Choose folder" if APP_LANG == "en" else "Klasör seç"), self.set_output.text() or str(Path.home())
        )
        if path:
            self.set_output.setText(path)

    def _effective_theme(self):
        sys_theme, sys_dark = _detect_system_theme()
        chosen = (self.config.get("theme") or "").strip().lower()
        if chosen in ("win10", "win11"):
            return chosen, sys_dark
        return sys_theme, sys_dark

    def _apply_theme(self) -> None:
        global _SYS_THEME, _SYS_DARK, _ACCENT_HEX, _ON_ACCENT_HEX, _TICK_BG_HEX
        _SYS_THEME, _SYS_DARK = self._effective_theme()
        theme, dark = _SYS_THEME, _SYS_DARK
        # Köşe biçimi temadan gelir: Windows 10 keskin, Windows 11 yumuşak.
        sharp_hint = (theme == "win10")
        _ACCENT_HEX = _detect_accent()
        _ON_ACCENT_HEX = _on_accent_hex(_ACCENT_HEX)
        t = _palette(theme, dark)
        _TICK_BG_HEX = t["thumb_bg"]
        accent_rgb = _hex_to_rgb(_ACCENT_HEX)
        acc_text = _rgb_hex(_mix_rgb(accent_rgb, (255, 255, 255), 0.55)) if dark else _rgb_hex(_mix_rgb(accent_rgb, (0, 0, 0), 0.22))
        app = QApplication.instance()
        if app is not None:
            app.setStyleSheet(_make_style(theme, dark=dark, accent=_ACCENT_HEX))
        sharp = sharp_hint
        for row in getattr(self, "rows", {}).values():
            try:
                row.check._sharp = sharp
                row.check._accent = _ACCENT_HEX
                row.check._on_accent = _ON_ACCENT_HEX
                row.check._tick_bg = _TICK_BG_HEX
                row.check.update()
            except Exception:
                pass
        try:
            r = 0 if sharp else (2 if theme == "win10" else 10)
            self._brand_mark.setStyleSheet(f"background: {_ACCENT_HEX}; color: {_ON_ACCENT_HEX}; border-radius: {r}px; font-size: 18px; font-weight: 700;")
        except Exception:
            pass
        try:
            self._apply_columns()
        except Exception:
            pass
        try:
            self._sync_gear_icon()
        except Exception:
            pass
        try:
            r2 = 0 if sharp else (2 if theme == "win10" else 14)
            self.cover.setStyleSheet(f"background: {t['thumb_bg']}; border-radius: {r2}px; color: {t['icon_dim']}; font-size: 30px;")
        except Exception:
            pass
        try:
            r3 = 0 if sharp else (2 if theme == "win10" else 20)
            self._empty_icon.setStyleSheet(f"background: {t['thumb_bg']}; border-radius: {r3}px; color: {t['icon_dim']}; font-size: 26px;")
        except Exception:
            pass
        try:
            self.saved_note.setStyleSheet(f"color: {acc_text};")
        except Exception:
            pass
        r_small = 0 if sharp else (1 if theme == "win10" else 10)
        for number in getattr(self, "_step_numbers", []):
            try:
                number.setStyleSheet(f"background: rgba({accent_rgb[0]}, {accent_rgb[1]}, {accent_rgb[2]}, 0.14); color: {acc_text}; border-radius: {r_small}px; font-size: 11px; font-weight: 700;")
            except Exception:
                pass
        try:
            self.sys_accent_swatch.setStyleSheet(f"background: {_ACCENT_HEX}; border: 1px solid {t['ctrl_border']}; border-radius: {0 if sharp else 4}px;")
        except Exception:
            pass
        self._sync_theme_buttons()
        self._sync_system_info()

    @Slot()
    def _refresh_update_info(self) -> None:
        """Araç sürümlerini gösterir: yt-dlp, spotdl, ffmpeg, Deno."""

        if not hasattr(self, "upd_status_label"):
            return
        try:
            st = update_status()
            parts = []
            for name in ("yt-dlp", "spotdl", "ffmpeg", "deno"):
                info = st.get(name) or {}
                cur = info.get("current") or "?"
                tag = " (güncel)" if info.get("updated") else ""
                label = name.upper() if name == "yt-dlp" else name
                if name == "deno":
                    label = "Deno"
                parts.append(f"{label} {cur}{tag}")
            self.upd_status_label.setText(" · ".join(parts))
            self.update_btn.setEnabled(True)
        except Exception:
            pass

    def _show_update_progress(self, message: str) -> None:
        """Kontrol sırasında son adımı ekranda gösterir."""
        if hasattr(self, "upd_status_label"):
            self.upd_status_label.setText(message)
        if hasattr(self, "update_btn"):
            self.update_btn.setText(message[:60])

    def _on_update_done(self, result, error=None) -> None:
        """Arka plan kontrolü bitince ana parçada çalışır."""
        cb = getattr(self, "_update_done_cb", None)
        if cb is not None:
            cb(result, error)

    def _on_update_now(self) -> None:
        """Dört aracı birden kontrol eder ve yenisi varsa günceller."""

        if getattr(self, "_updating", False):
            return
        self._updating = True
        if hasattr(self, "update_btn"):
            self.update_btn.setEnabled(False)
            self.update_btn.setText("Kontrol ediliyor…")
        if hasattr(self, "upd_status_label"):
            self.upd_status_label.setText("Her araç tek tek kontrol ediliyor…")

        def _done(result, error=None) -> None:
            self._updating = False
            if hasattr(self, "update_btn"):
                self.update_btn.setEnabled(True)
                self.update_btn.setText("Tümünü kontrol et ve güncelle")
            if error:
                self._toast(f"Güncelleme yapılamadı: {error}", "error")
                self._refresh_update_info()
                return
            if (result or {}).get("busy"):
                self._toast("Güncelleme kontrolü zaten sürüyor, bitince sürümler yenilenir.")
                self._refresh_update_info()
                return
            updated = (result or {}).get("updated") or []
            failed = (result or {}).get("failed") or []
            if updated:
                self._toast(
                    "Sürümler güncellendi: " + ", ".join(updated)
                    + ". Yeni sürümler bir sonraki indirmede kullanılır.",
                    "success",
                )
            elif failed:
                self._toast(
                    "Bazı sürümler güncellenemedi (internet?): "
                    + ", ".join(failed)
                    + ". Eski sürümler kullanılmaya devam ediyor.",
                    "error",
                )
            else:
                self._toast("Her şey güncel. Yeni sürüm yok.")
            self._refresh_update_info()

        self._update_done_cb = _done

        def log_message(m: str) -> None:
            # Hem ekrana yaz (ilerleme görünsün) hem günlüğe.
            # İş parçacığından QTimer.singleShot çağrısı kaybolabilir;
            # Signal ile ana parçaya güvenli geçilir.
            try:
                self.update_progress.emit(m)
            except Exception:
                pass
            try:
                import logging

                logging.getLogger("melodi.updater").info(m)
            except Exception:
                pass

        def _work() -> None:
            try:
                result = check_all(log_message)
                self.update_done.emit(result, None)
            except Exception as exc:
                self.update_done.emit(None, exc)

        threading.Thread(target=_work, name="melodi-manual-update", daemon=True).start()

    def _sync_system_info(self) -> None:
        if not hasattr(self, "sys_info"):
            return
        theme_name = "Windows 11" if _SYS_THEME == "win11" else "Windows 10"
        if APP_LANG == "en":
            mode = "Dark" if _SYS_DARK else "Light"
            lang_name = "Turkish" if _detect_language() == "tr" else "English (system)"
            self.sys_info.setText(f"Language: {lang_name} | Theme: {theme_name} ({mode}) | Accent: {_ACCENT_HEX}")
        else:
            mode = "Koyu" if _SYS_DARK else "Açık"
            lang_name = "Türkçe" if _detect_language() == "tr" else "İngilizce (sistem)"
            self.sys_info.setText(f"Dil: {lang_name} | Tema: {theme_name} ({mode}) | Vurgu rengi: {_ACCENT_HEX}")

    def _sync_theme_buttons(self) -> None:
        theme, _ = self._effective_theme()
        pairs = []
        if hasattr(self, "theme_win10"):
            pairs.append((self.theme_win10, theme == "win10"))
            pairs.append((self.theme_win11, theme == "win11"))
        for btn, active in pairs:
            btn.setProperty("selected", "true" if active else "false")
            btn.style().unpolish(btn)
            btn.style().polish(btn)
            btn.update()

    def _set_theme(self, theme: str) -> None:
        if (self.config.get("theme") or "").strip().lower() == theme:
            self._sync_theme_buttons(); return
        self.config = save_config({"theme": theme})
        self._apply_theme()

    _TEXT_EN = {
        "Spotify indirici": "Spotify downloader",
        "İndir": "Download",
        "Ayarlar": "Settings",
        "Playlist indir": "Download playlist",
        "Spotify bağlantısını yapıştır, şarkıları seç, yüksek kalitede indir.": "Paste a Spotify link, choose songs, download in high quality.",
        "Playlist · Albüm · Tek şarkı · spotify.link kısa bağlantıları desteklenir.": "Playlist · Album · Single song · spotify.link short links are supported.",
        "Analiz Et": "Analyze",
        "Okunuyor…": "Reading…",
        "Henüz bir şey seçilmedi": "Nothing selected yet",
        "Spotify'da playlist'i aç.": "Open the playlist in Spotify.",
        "Paylaş → Bağlantıyı kopyala seçeneğine dokun.": "Tap Share → Copy link.",
        "Bağlantıyı yukarıdaki alana yapıştır.": "Paste the link into the field above.",
        "Tümünü seç": "Select all",
        "Tümünün seçimini kaldır": "Deselect all",
        "Spotify'da aç": "Open in Spotify",
        "0 şarkı seçili": "0 songs selected",
        "Şarkı ara…": "Search songs…",
        "İnmeyen şarkılar": "Songs that did not download",
        "İnmeyenleri tekrar dene": "Retry failed songs",
        "Sıraya ekle": "Add to queue",
        "Kuyruk": "Queue",
        "Kuyruğu temizle": "Clear queue",
        "Duraklat": "Pause",
        "Devam et": "Resume",
        "Bildirim": "Notifications",
        "İndirme bitince Windows bildirimi göster": "Show a Windows notification when the download finishes",
        "İndiriliyor": "Downloading",
        "İptal": "Cancel",
        "Klasörü aç": "Open folder",
        "Tercihler bu bilgisayarda saklanır.": "Preferences are stored on this computer.",
        "İndirme klasörü": "Download folder",
        "Şarkılar bu klasöre, alt klasör olarak playlist adıyla kaydedilir.": "Songs are saved in this folder, in a subfolder named after the playlist.",
        "Gözat": "Browse",
        "Varsayılan kalite": "Default quality",
        "Ses kaynağı YouTube Music'tir. Dosya seçtiğin biçime dönüştürülür.": "The audio source is YouTube Music. The file is converted to the format you choose.",
        "Sistem": "System",
        "Dil, tema ve vurgu rengi sistem ayarlarından alınır. Bilgisayarda değiştirirsen uygulama yeniden açılınca uygular.": "Language, theme and accent colour come from your system settings. If you change them, the app applies them when it next opens.",
                "Görünüm": "Appearance",
                "Windows 10 keskin köşeler kullanır. Windows 11 yumuşak köşeler kullanır. Tema açılışta sistemden gelir; buradan elle de seçebilirsin. Açık/koyu ve vurgu rengi sistemden gelir.": "Windows 10 uses sharp corners. Windows 11 uses soft corners. The theme comes from the system at startup; you can also pick it here. Light/dark and accent colour come from the system.",
        "Kaydedildi": "Saved",
        "Ayarları kaydet": "Save settings",
        "Nasıl çalışır?": "How does it work?",
        "Spotify'dan yalnızca şarkı bilgisi ve kapak görseli alınır. Ses, YouTube Music üzerinden bulunup seçtiğin biçime dönüştürülür. Spotify'ın kendi ses akışı indirilmez.": "Only song info and cover art come from Spotify. Audio is found on YouTube Music and converted to your chosen format. Spotify's own audio stream is not downloaded.",
        "Ad": "Name",
        "Sıra": "No.",
        "Süre": "Duration",
        "Durum": "Status",
        "PLAYLIST": "PLAYLIST",
        "ALBÜM": "ALBUM",
        "ŞARKI": "SONG",
        "LİSTE": "LIST",
    }
    _DYN_EN = [
        ("Önce bir Spotify bağlantısı yapıştır.", "Paste a Spotify link first."),
        ("Önce bir Spotify bağlantısı analiz et.", "Analyze a Spotify link first."),
        ("En az bir şarkı seç.", "Select at least one song."),
        ("İndirme başlıyor…", "Download starting…"),
        ("Liste okunuyor…", "Reading list…"),
        ("İndirme hazırlanıyor…", "Preparing download…"),
        ("Liste ve şarkılar kontrol ediliyor.", "Checking the list and songs."),
        ("Sıraya alındı, birazdan başlar.", "Queued, it will start soon."),
        ("şarkı seçili", "songs selected"),
        ("şarkı bulundu.", "songs found."),
        ("Liste hazırlanıyor…", "Preparing list…"),
        ("şarkı indirildi", "songs downloaded"),
        ("şarkı zaten vardı", "songs already existed"),
        ("şarkı indirilemedi", "songs could not be downloaded"),
        ("şarkı inmedi", "songs did not download"),
        ("şarkı indiriliyor…", "songs downloading…"),
        ("şarkı yeniden denenecek…", "songs will be retried…"),
        ("Yeni şarkı yok", "No new songs"),
        ("Tüm şarkılar indirildi.", "All songs downloaded."),
        ("Ayarlar kaydedildi.", "Settings saved."),
        ("İndirme başarısız oldu.", "Download failed."),
        ("İndirme iptal edildi.", "Download cancelled."),
        ("İndirme duraklatıldı.", "Download paused."),
        ("Duraklatıldı. Süren şarkı bitince indirme bekler.", "Paused. The download waits until the current song finishes."),
        ("Duraklatıldı. Devam etmek için “Devam et” düğmesine bas.", "Paused. Press Resume to continue."),
        ("İndirme sürüyor.", "Download running."),
        ("şarkı sıraya eklendi.", "songs added to the queue."),
        ("Kuyruk temizlendi.", "Queue cleared."),
        ("işlem durduruldu.", "operation stopped."),
        ("şarkı", "songs"),
    ]

    def _translate_dynamic(self, text: str) -> str:
        if APP_LANG != "en" or not text:
            return text
        out = text
        for tr, en in sorted(self._DYN_EN, key=lambda p: -len(p[0])):
            out = out.replace(tr, en)
        return out

    def _apply_language(self) -> None:
        if APP_LANG != "en":
            return
        title = self._TEXT_EN.get(self.windowTitle())
        if title:
            self.setWindowTitle(title)
        for widget in self.findChildren(QWidget):
            try:
                if hasattr(widget, "text") and hasattr(widget, "setText"):
                    cur = widget.text()
                    if cur:
                        stripped = cur.strip()
                        # preserve leading spaces used in nav buttons
                        lead = cur[:len(cur) - len(cur.lstrip())]
                        if stripped in self._TEXT_EN:
                            widget.setText(lead + self._TEXT_EN[stripped])
                        elif stripped.startswith("İndir ("):
                            num = stripped[len("İndir ("):-1]
                            widget.setText(lead + f"Download ({num})")
                if isinstance(widget, QLineEdit):
                    ph = widget.placeholderText()
                    if ph and ("Şarkı ara" in ph or "open.spotify" in ph):
                        widget.setPlaceholderText("Search songs…" if "Şarkı" in ph else "https://open.spotify.com/playlist/…  album or song links work too")
                if isinstance(widget, QComboBox):
                    for i in range(widget.count()):
                        item = widget.itemText(i)
                        if item in self._TEXT_EN:
                            widget.setItemText(i, self._TEXT_EN[item])
                        elif "kay" in item or "kbps" in item.lower():
                            # QUALITIES labels in mixed lang; translate known suffixes
                            new = item.replace("(en yüksek)", "(highest)").replace("(küçük dosya)", "(small file)").replace("kayıpsız kapsayıcı", "lossless container")
                            widget.setItemText(i, new)
            except Exception:
                pass

    def _save_settings(self) -> None:
        self.config = save_config(
            {
                "output_dir": self.set_output.text().strip(),
                "quality": self.set_quality.currentData() or "mp3-320",
                "theme": self.config.get("theme", ""),
                "notify": self.set_notify.isChecked(),
            }
        )
        self.set_output.setText(self.config.get("output_dir", ""))
        self._sync_quality()
        self.saved_note.setVisible(True)
        QTimer.singleShot(2200, lambda: self.saved_note.setVisible(False))
        self._toast("Ayarlar kaydedildi.")

    # --- listeleme --------------------------------------------------------

    def _analyze(self) -> None:
        url = self.url_edit.text().strip()
        if not url:
            self._toast("Önce bir Spotify bağlantısı yapıştır.")
            return
        self._resolve_seq += 1
        self._resolve_token = self._resolve_seq
        self.analyze_btn.setEnabled(False)
        self.analyze_btn.setText("Okunuyor…")
        self._toast("Liste okunuyor…")
        self._show_loading()
        self.resolver.start(url)

    def _on_resolve_failed(self, message: str, token: object = None) -> None:
        if token is not None and token != getattr(self, "_resolve_token", token):
            return  # eski isteğin hatası yeni listeyi ezmesin
        self._hide_loading()
        self.analyze_btn.setEnabled(True)
        self.analyze_btn.setText("Analiz Et")
        self._toast(message)

    def _on_resolved(self, payload: Dict[str, Any], songs: List[Any], cover: bytes, token: object = None) -> None:
        if token is not None and token != getattr(self, "_resolve_token", token):
            return  # yavaş gelen eski sonuç yeni listeyi ezmesin
        self._hide_loading()
        self.analyze_btn.setEnabled(True)
        self.analyze_btn.setText("Analiz Et")
        self.payload = payload
        self.songs = songs
        # İndirme sürerken yeni liste analiz edilirse süren iş durdurulmaz:
        # arka planda devam eder, iş kutusu onu gösterir.
        self.failed_items = []
        self.failed_card.setVisible(False)
        self.job_card.setVisible(False)

        labels = {"playlist": "PLAYLIST", "album": "ALBÜM" if APP_LANG != "en" else "ALBUM", "track": "ŞARKI" if APP_LANG != "en" else "SONG"}
        self.type_chip.setText(labels.get(payload.get("type", ""), "LİSTE"))

        if cover:
            pixmap = QPixmap()
            if pixmap.loadFromData(cover):
                self.cover.setText("")
                self.cover.setPixmap(_rounded(pixmap, 96, 14))
        else:
            self.cover.setPixmap(QPixmap())
            self.cover.setText("♪")

        self.empty_card.setVisible(False)
        self.preview_card.setVisible(True)
        self.tracks_card.setVisible(True)
        self.name_label.setText(payload.get("name") or "Liste")
        meta = [
            payload.get("owner") or "Spotify",
            self._translate_dynamic(f"{payload.get('total', len(songs))} şarkı"),
            _fmt_total(payload.get("duration", 0)),
        ]
        self.meta_label.setText(" · ".join(part for part in meta if part))
        self.desc_label.setText(payload.get("description") or "")
        self.desc_label.setVisible(bool(payload.get("description")))
        self.total_label.setText(f"/ {payload.get('total', len(songs))}")

        self._fill_rows(payload.get("tracks", []))

    def _fill_rows(self, tracks: List[Dict[str, Any]]) -> None:
        # Eski satırları temizle.
        while self.rows_layout.count() > 1:
            item = self.rows_layout.takeAt(0)
            widget = item.widget()
            if widget is not None:
                widget.deleteLater()

        self.rows = {}
        self._pending_tracks = list(tracks)
        self._row_token += 1
        self._total_tracks = len(tracks)
        # Uzun listelerde pencere donmasın: satırlar parça parça kurulur.
        QTimer.singleShot(0, lambda: self._build_rows(self._row_token))

    def _build_rows(self, token: int) -> None:
        if token != self._row_token:
            return

        chunk = self._pending_tracks[:120]
        del self._pending_tracks[:120]
        for track in chunk:
            row = SongRow(track, self.rows_host)
            try:
                row.check._accent = _ACCENT_HEX
                row.check._on_accent = _ON_ACCENT_HEX
                row.check._tick_bg = _TICK_BG_HEX
                # Köşe biçimi temadan gelir: Windows 10 keskin, Windows 11 yumuşak.
                theme_now, _ = self._effective_theme()
                row.check._sharp = theme_now == "win10"
            except Exception:
                pass
            try:
                row.apply_columns(self.col_order, self.col_widths)
            except Exception:
                pass
            row.check.toggled.connect(self._update_selection)
            self.rows_layout.insertWidget(self.rows_layout.count() - 1, row)
            row.show()
            if row.track_id:
                self.rows[row.track_id] = row

        QTimer.singleShot(0, self._request_visible_covers)

        if self._pending_tracks:
            self._toast(f"Liste hazırlanıyor… {len(self.rows)} / {self._total_tracks}")
            self.download_btn.setEnabled(False)
            QTimer.singleShot(0, lambda: self._build_rows(token))
            return

        self._select_all()
        self._toast(f"{self._total_tracks} şarkı bulundu.", "success")

    def _all_rows(self) -> List[SongRow]:
        """Mükerrer kimlikli satırlar dahil tüm satır widget'ları."""
        rows: List[SongRow] = []
        for i in range(self.rows_layout.count() - 1):
            widget = self.rows_layout.itemAt(i).widget()
            if widget is not None:
                rows.append(widget)  # type: ignore[arg-type]
        return rows or list(self.rows.values())

    def _visible_rows(self) -> List[SongRow]:
        return [row for row in self._all_rows() if not row.isHidden()]

    def _apply_filter(self, text: str) -> None:
        query = (text or "").strip().lower()
        for row in self._all_rows():
            row.setVisible(not query or query in row.search_text)
        self._update_selection()

    def _select_all(self) -> None:
        rows = self._visible_rows()
        for row in rows:
            row.check.blockSignals(True)
            row.check.setChecked(True)
            row.check.blockSignals(False)
        self._update_selection()

    def _select_none(self) -> None:
        for row in self._all_rows():
            row.check.blockSignals(True)
            row.check.setChecked(False)
            row.check.blockSignals(False)
        self._update_selection()

    def _selected_ids(self) -> List[str]:
        # Mükerrer kimlik tek kez döner (Manager zaten tekilleştirir).
        seen: List[str] = []
        for row in self._all_rows():
            if row.check.isChecked() and row.track_id and row.track_id not in seen:
                seen.append(row.track_id)
        return seen

    def _update_selection(self) -> None:
        # Aynı şarkı listede iki kez varsa tek şarkı sayılır (_selected_ids ile aynı).
        count = len(self._selected_ids())
        self.count_label.setText(self._translate_dynamic(f"{count} şarkı seçili"))
        self.download_btn.setText(self._translate_dynamic(f"İndir ({count})" if count else "İndir"))
        ready = bool(count) and self.payload is not None
        self.download_btn.setEnabled(ready and not self.busy)
        if hasattr(self, "enqueue_btn"):
            self.enqueue_btn.setEnabled(ready)

    def _sync_quality(self) -> None:
        index = self.quality_box.findData(self.config.get("quality", "mp3-320"))
        if index >= 0:
            self.quality_box.blockSignals(True)
            self.quality_box.setCurrentIndex(index)
            self.quality_box.blockSignals(False)

    def _quality_changed(self) -> None:
        key = self.quality_box.currentData()
        if key:
            self.config = save_config({**self.config, "quality": key})

    # --- indirme ----------------------------------------------------------

    def _download(self) -> None:
        ids = self._selected_ids()
        if not ids:
            self._toast("En az bir şarkı seç.")
            return
        self._start_job(ids)

    def _start_job(self, ids: List[str], url: str = "", quality: str = "") -> None:
        if self.busy:
            return
        target = url or (self.payload or {}).get("url") or ""
        if not target:
            self._toast("Önce bir Spotify bağlantısı analiz et.")
            return

        self.busy = True
        self._cancel_requested = False
        self.failed_card.setVisible(False)
        self.job_card.setVisible(True)
        self.job_title.setText("İndirme hazırlanıyor…")
        self.job_sub.setText("Liste ve şarkılar kontrol ediliyor.")
        self.progress.setValue(0)
        self.job_count.setText("0/0")
        self.cancel_btn.setVisible(True)
        self.pause_btn.setText(self._pause_text(False))
        self.pause_btn.setVisible(True)
        self.pause_btn.setEnabled(True)
        self.open_btn.setVisible(False)
        self._update_selection()
        for track_id in ids:
            for row in self._all_rows():
                if row.track_id == str(track_id):
                    row.set_status("queued")
        self._toast("İndirme başlıyor…")

        threading.Thread(
            target=self._start_job_worker,
            args=(target, ids, quality or self.quality_box.currentData() or "mp3-320"),
            name="melodi-start",
            daemon=True,
        ).start()

    def _start_job_worker(self, url: str, ids: List[str], quality: str) -> None:
        try:
            job = manager.start(
                url=url,
                track_ids=ids,
                quality=quality,
                output_dir=self.config.get("output_dir", ""),
            )
        except Exception as exc:
            self.job_failed.emit(str(exc))
            return
        self.job_ready.emit(job)

    def _on_job_ready(self, job: Job) -> None:
        if getattr(self, "_cancel_requested", False):
            # Kullanıcı hazırlık sırasında iptal etti: iş hiç başlamasın.
            self._cancel_requested = False
            job.cancel()
            job.mark_unfinished("", status="cancelled")
            job.set(status="cancelled", current=None)
            self.job = None
            self.busy = False
            self.job_card.setVisible(False)
            self._reset_waiting_statuses()
            self._update_selection()
            QTimer.singleShot(0, self._start_next_queued)
            return
        self.job = job
        self.job_url = job.url
        self.job_folder = str(job.folder)
        self.job_card.setVisible(True)

    def _reset_waiting_statuses(self) -> None:
        """Gerçekten sırada olmayan satırları "Seçilmedi" durumuna çeker."""

        for row in self._all_rows():
            if row.status_state in ("queued", "active"):
                row.set_status("not_selected")

    def _on_job_failed(self, message: str) -> None:
        self.busy = False
        self.job_card.setVisible(False)
        self._reset_waiting_statuses()
        self._update_selection()
        self._toast(message)
        QTimer.singleShot(0, self._start_next_queued)

    def _poll(self) -> None:
        if not self.job:
            return
        snapshot = self.job.snapshot()
        self._apply_snapshot(snapshot)
        if snapshot["status"] in ("done", "error", "cancelled"):
            self.job = None
            self.busy = False
            self._update_selection()
            # Sırada liste varsa onu başlat.
            QTimer.singleShot(0, self._start_next_queued)

    def _apply_snapshot(self, snapshot: Dict[str, Any]) -> None:
        _terminal_seen = getattr(self, "_terminal_job_id", None)
        _is_terminal = (snapshot.get("status") or "") not in ("queued", "running", "")
        if _is_terminal and _terminal_seen == snapshot.get("id"):
            _is_terminal = False  # aynı iş için tekrar bildirim gösterme
        total = snapshot.get("total") or 0
        finished = snapshot.get("finished") or 0
        self.progress.setValue(round(finished / total * 100) if total else 0)
        self.job_count.setText(f"{finished}/{total}")

        status = snapshot.get("status") or ""
        self.job_title.setText(
            f"{snapshot.get('title', 'Liste')} — {(_JOB_EN if APP_LANG == 'en' else _JOB_TR).get(status, status)}"
        )

        sub = snapshot.get("folder") or ""
        if status == "running" and snapshot.get("paused"):
            sub = "Duraklatıldı. Devam etmek için “Devam et” düğmesine bas."
        elif status == "running" and snapshot.get("current"):
            sub = snapshot["current"]
        elif status == "queued":
            sub = "Sıraya alındı, birazdan başlar."
        elif status == "done":
            fresh = max(0, (snapshot.get("done") or 0) - (snapshot.get("skipped") or 0))
            parts = []
            if fresh:
                parts.append(f"{fresh} şarkı indirildi")
            if snapshot.get("skipped"):
                parts.append(f"{snapshot['skipped']} şarkı zaten vardı")
            if snapshot.get("failed"):
                parts.append(f"{snapshot['failed']} şarkı indirilemedi")
            sub = f"{', '.join(parts) or 'Yeni şarkı yok'} · {snapshot.get('folder', '')}"
        elif status == "error":
            sub = snapshot.get("error") or "İndirme başarısız oldu."
        elif status == "cancelled":
            sub = f"{snapshot.get('done', 0)} şarkı indirildi, işlem durduruldu."
        self.job_sub.setText(self._translate_dynamic(sub))

        busy = status in ("queued", "running")
        self.cancel_btn.setVisible(busy)
        self.pause_btn.setVisible(busy)
        self.pause_btn.setText(self._pause_text(bool(snapshot.get("paused"))))
        self.open_btn.setVisible(not busy)

        rows_by_id: Dict[str, List[SongRow]] = {}
        for row in self._all_rows():
            rows_by_id.setdefault(row.track_id, []).append(row)
        for item in snapshot.get("items") or []:
            state = item.get("status") or "not_selected"
            for row in rows_by_id.get(str(item.get("track_id") or ""), []):
                row.set_status(state, item.get("error"))

        if _is_terminal:
            self._terminal_job_id = snapshot.get("id")
        if not busy and _is_terminal:
            # Bu işte olmayan (seçili olmayan) şarkılar "Sırada" kalmasın.
            in_job = {
                str(item.get("track_id") or "")
                for item in snapshot.get("items") or []
            }
            for row in self._all_rows():
                if row.track_id not in in_job and not row.isHidden():
                    row.set_status("not_selected")
            self._show_failures(snapshot)
            if status == "done":
                if snapshot.get("failed"):
                    self._toast(f"Bitti. {snapshot['failed']} şarkı indirilemedi.")
                elif snapshot.get("skipped"):
                    self._toast(f"Bitti. {snapshot['skipped']} şarkı zaten vardı.")
                else:
                    self._toast("Tüm şarkılar indirildi.")
            elif status == "error":
                self._toast(snapshot.get("error") or "İndirme başarısız oldu.")
            self._notify_finished(snapshot, status)

    def _show_failures(self, snapshot: Dict[str, Any]) -> None:
        failed = [item for item in snapshot.get("items") or [] if item.get("status") == "error"]
        self.failed_items = failed
        while self.failed_box.count():
            item = self.failed_box.takeAt(0)
            widget = item.widget()
            if widget is not None:
                widget.deleteLater()

        self.failed_card.setVisible(bool(failed))
        if not failed:
            return

        self.failed_count.setText(self._translate_dynamic(f"{len(failed)} şarkı inmedi"))
        self.retry_btn.setEnabled(not self.busy)
        for item in failed:
            line = QWidget()
            line.setObjectName("failedLine")
            layout = QHBoxLayout(line)
            layout.setContentsMargins(0, 0, 0, 0)
            layout.setSpacing(14)
            name = QLabel(str(item.get("name") or ""))
            name.setStyleSheet("font-weight: 600;")
            name.setMinimumWidth(230)
            artist = QLabel(", ".join(item.get("artists") or []))
            artist.setObjectName("dim")
            artist.setMinimumWidth(150)
            reason = QLabel(item.get("error") or "Neden yazılmadı.")
            reason.setWordWrap(True)
            reason.setStyleSheet("color: #FFB3BB;")
            reason.setAlignment(Qt.AlignmentFlag.AlignRight | Qt.AlignmentFlag.AlignVCenter)
            layout.addWidget(name)
            layout.addWidget(artist)
            layout.addWidget(reason, 1)
            self.failed_box.addWidget(line)

    # --- bildirimler ------------------------------------------------------

    def _notify_finished(self, snapshot: Dict[str, Any], status: str = "done") -> None:
        """İndirme bitince Windows bildirimi gösterir."""

        if not bool(self.config.get("notify", True)):
            return
        title = str(snapshot.get("title") or "Melodi")
        if status == "error":
            message = str(snapshot.get("error") or "İndirme başarısız oldu.")
        else:
            fresh = max(0, (snapshot.get("done") or 0) - (snapshot.get("skipped") or 0))
            parts = []
            if fresh:
                parts.append(f"{fresh} şarkı indirildi")
            if snapshot.get("skipped"):
                parts.append(f"{snapshot['skipped']} şarkı zaten vardı")
            if snapshot.get("failed"):
                parts.append(f"{snapshot['failed']} şarkı indirilemedi")
            message = ", ".join(parts) + "." if parts else "Yeni şarkı yok."
        message = self._translate_dynamic(message)

        def _work() -> None:
            sent = False
            try:
                from server import notify

                sent = notify.toast(title, message)
            except Exception:
                sent = False
            if not sent:
                # Yedek: Windows bildirim alanı balonu (Qt'nin yerel yolu).
                self.tray_message.emit(title, message)

        threading.Thread(target=_work, name="melodi-notify", daemon=True).start()

    def _tray_notify(self, title: str, message: str) -> None:
        """Yedek bildirim: Windows bildirim alanı balonu."""

        try:
            if self._tray is None:
                self._tray = QSystemTrayIcon(self.windowIcon(), self)
                self._tray.show()
            self._tray.showMessage(
                title, message, QSystemTrayIcon.MessageIcon.Information, 7000
            )
        except Exception:
            pass

    # --- kuyruk -----------------------------------------------------------

    def _sync_queue(self) -> None:
        label = getattr(self, "queue_label", None)
        if label is None:
            return
        total = sum(len(entry.get("ids") or []) for entry in self.queue)
        card = getattr(self, "queue_card", None)
        if card is not None:
            card.setVisible(bool(self.queue))
        if not self.queue:
            label.setText("")
            label.setToolTip("")
            return
        if APP_LANG == "en":
            label.setText(f"Queue: {len(self.queue)} lists · {total} songs")
        else:
            label.setText(f"Kuyruk: {len(self.queue)} liste · {total} şarkı")
        label.setToolTip("\n".join(str(entry.get("name") or "") for entry in self.queue))

    def _enqueue(self) -> None:
        """Seçili şarkıları kuyruğa ekler; indirme sırayla yapılır."""

        ids = self._selected_ids()
        if not ids:
            self._toast("En az bir şarkı seç.")
            return
        url = (self.payload or {}).get("url") or ""
        if not url:
            self._toast("Önce bir Spotify bağlantısı analiz et.")
            return
        self.queue.append(
            {
                "url": url,
                "name": str((self.payload or {}).get("name") or "Liste"),
                "ids": list(ids),
                "quality": self.quality_box.currentData() or "mp3-320",
            }
        )
        self._sync_queue()
        self._toast(f"{len(ids)} şarkı sıraya eklendi.")
        if not self.busy:
            QTimer.singleShot(0, self._start_next_queued)

    def _clear_queue(self) -> None:
        self.queue = []
        self._sync_queue()
        self._toast("Kuyruk temizlendi.")

    def _start_next_queued(self) -> None:
        """Sıradaki listeyi başlatır (iş bitince kendiliğinden çağrılır)."""

        if self.busy or not self.queue:
            return
        entry = self.queue.pop(0)
        self._sync_queue()
        ids = [str(track_id) for track_id in (entry.get("ids") or []) if track_id]
        if not ids:
            QTimer.singleShot(0, self._start_next_queued)
            return
        self._start_job(ids, str(entry.get("url") or ""), str(entry.get("quality") or ""))

    # --- duraklatma -------------------------------------------------------

    def _pause_text(self, paused: bool) -> str:
        if APP_LANG == "en":
            return "Resume" if paused else "Pause"
        return "Devam et" if paused else "Duraklat"

    def _toggle_pause(self) -> None:
        job = self.job
        if job is None:
            return
        if job.paused:
            job.resume()
            self.pause_btn.setText(self._pause_text(False))
            self._toast("İndirme sürüyor.")
        else:
            job.pause()
            self.pause_btn.setText(self._pause_text(True))
            self._toast("Duraklatıldı. Süren şarkı bitince indirme bekler.")

    def _cancel(self) -> None:
        """İptal düğmesi: indirmeyi hemen durdurur, kuyruğu boşaltır."""

        job = self.job
        if job is None:
            if self.busy:
                # İş henüz kurulmadı (liste çözülüyor). Kurulunca iptal edilir.
                self._cancel_requested = True
                self.busy = False
                self.job_card.setVisible(False)
                self._reset_waiting_statuses()
                self._update_selection()
                self._toast("İndirme iptal edildi.")
            return

        # Kalan şarkılar hemen iptal sayılır; işçi parçacıkları yeni şarkı almaz
        # ve süren indirme bitince durur.
        job.cancel()
        job.mark_unfinished("", status="cancelled")
        job.set(status="cancelled", current=None)
        snapshot = job.snapshot()
        self.job = None
        self.busy = False
        self._update_selection()
        self._apply_snapshot(snapshot)
        self._terminal_job_id = snapshot.get("id")
        self._toast("İndirme iptal edildi.")
        QTimer.singleShot(0, self._start_next_queued)

    def _retry_failed(self) -> None:
        """Yalnızca inmeyen şarkıları yeniden indirir."""

        if self.busy:
            return
        ids = [str(item.get("track_id")) for item in self.failed_items if item.get("track_id")]
        if not ids:
            return
        self._start_job(ids, self.job_url)

    # --- diğer ------------------------------------------------------------

    def _open_spotify(self) -> None:
        if self.payload and self.payload.get("url"):
            QDesktopServices.openUrl(QUrl(self.payload["url"]))

    def _open_output(self) -> None:
        folder = self.job_folder or self.config.get("output_dir", "")
        if not folder:
            return
        error = _open_folder(Path(folder))
        if error:
            self._toast(error)

    # --- kapaklar ---------------------------------------------------------

    def _request_visible_covers(self) -> None:
        """Ekranda görünen satırların kapaklarını indirir."""

        if not self.rows or not hasattr(self, "scroll"):
            return

        viewport = self.scroll.viewport()
        origin = self.rows_host.mapFrom(viewport, QPoint(0, 0))
        area = QRect(origin, viewport.size()).adjusted(0, -220, 0, 220)

        for row in self._all_rows():
            if row.cover_done or row.cover_queued or not row.cover_url:
                continue
            if row.isHidden() or not area.intersects(QRect(row.pos(), row.size())):
                continue

            cached = self.cover_cache.get(row.cover_url)
            if cached is not None:
                row.set_cover(cached)
                continue

            row.cover_queued = True
            self.cover_waiting.setdefault(row.cover_url, []).append(row)
            self.cover_loader.request(row.cover_url)

    def _on_cover_loaded(self, url: str, data: bytes) -> None:
        rows = self.cover_waiting.pop(url, [])
        image = QImage.fromData(data) if data else QImage()

        if image.isNull():
            for row in rows:
                row.cover_done = True
            return

        pixmap = _rounded(QPixmap.fromImage(image), 44, 10)
        self.cover_cache[url] = pixmap
        for row in rows:
            row.set_cover(pixmap)

    # --- bildirimler ------------------------------------------------------

    def _build_loading_overlay(self) -> None:
        """Liste okunurken pencerenin üstüne gelen yükleme katmanı."""

        overlay = QWidget(self)
        overlay.setObjectName("loadingOverlay")
        overlay.setAttribute(Qt.WidgetAttribute.WA_StyledBackground, True)
        outer = QVBoxLayout(overlay)
        outer.setContentsMargins(24, 24, 24, 24)
        outer.setAlignment(Qt.AlignmentFlag.AlignCenter)

        card = QFrame()
        card.setObjectName("loadingCard")
        card.setFixedWidth(330)
        inner = QVBoxLayout(card)
        inner.setContentsMargins(24, 20, 24, 20)
        inner.setSpacing(10)

        en = APP_LANG == "en"
        title = QLabel("Liste okunuyor…" if not en else "Reading the list…")
        title.setObjectName("loadingText")
        title.setAlignment(Qt.AlignmentFlag.AlignCenter)
        inner.addWidget(title)

        sub = QLabel(
            "Spotify bağlantısı çözülüyor, şarkılar hazırlanıyor."
            if not en
            else "Resolving the Spotify link and preparing songs."
        )
        sub.setObjectName("loadingSub")
        sub.setWordWrap(True)
        sub.setAlignment(Qt.AlignmentFlag.AlignCenter)
        inner.addWidget(sub)

        warn = QLabel(
            "Büyük listelerde işlem biraz uzayabilir."
            if not en
            else "The process can take a little longer for large lists."
        )
        warn.setObjectName("loadingWarn")
        warn.setWordWrap(True)
        warn.setAlignment(Qt.AlignmentFlag.AlignCenter)
        inner.addWidget(warn)

        bar = QProgressBar()
        bar.setObjectName("loadingBar")
        bar.setRange(0, 0)  # belirsiz: kendi kendine akan çubuk
        bar.setTextVisible(False)
        bar.setFixedHeight(6)
        inner.addWidget(bar)

        outer.addWidget(card)
        self.loading_overlay = overlay
        overlay.hide()

    def _show_loading(self) -> None:
        overlay = getattr(self, "loading_overlay", None)
        if overlay is not None:
            overlay.setGeometry(self.rect())
            overlay.show()
            overlay.raise_()
        try:
            self._blur.setEnabled(True)
        except Exception:
            pass

    def _hide_loading(self) -> None:
        overlay = getattr(self, "loading_overlay", None)
        if overlay is not None:
            overlay.hide()
        try:
            self._blur.setEnabled(False)
        except Exception:
            pass

    def resizeEvent(self, event) -> None:  # noqa: N802
        super().resizeEvent(event)
        self._place_toasts()
        overlay = getattr(self, "loading_overlay", None)
        if overlay is not None:
            overlay.setGeometry(self.rect())

    def _place_toasts(self) -> None:
        if not hasattr(self, "toast_host"):
            return
        self.toast_layout.activate()
        self.toast_host.adjustSize()
        width = self.toast_host.width()
        height = self.toast_host.height()
        self.toast_host.move(self.width() - width - 26, self.height() - height - 26)
        self.toast_host.raise_()

    def _toast(self, message: str, kind: str = "") -> None:
        message = self._translate_dynamic(message)
        self.status_label.setText(message)

        toast = QFrame(self.toast_host)
        toast.setObjectName("toast")
        toast.setProperty("kind", kind)
        toast.setMaximumWidth(430)
        toast.setMinimumHeight(40)
        layout = QHBoxLayout(toast)
        layout.setContentsMargins(14, 10, 14, 10)
        label = QLabel(message)
        label.setObjectName("toastText")
        label.setWordWrap(True)
        label.setMinimumHeight(20)
        layout.addWidget(label)
        self.toast_layout.addWidget(toast)
        self.toast_layout.activate()
        toast.adjustSize()
        self.toast_host.show()
        self._place_toasts()
        QTimer.singleShot(0, self._place_toasts)

        def remove() -> None:
            toast.deleteLater()
            QTimer.singleShot(0, self._finish_toasts)

        QTimer.singleShot(4800, remove)

    def _finish_toasts(self) -> None:
        if self.toast_layout.count() == 0:
            self.toast_host.hide()
        self._place_toasts()


def _startup_update(window: "MainWindow") -> None:
    """Açılışta arka planda yt-dlp/spotdl güncellemesini dener."""

    def _work() -> None:
        try:
            check_all()
        except Exception:
            pass

        try:
            from PySide6.QtCore import QMetaObject, Qt as _Qt

            QMetaObject.invokeMethod(window, "_refresh_update_info", _Qt.ConnectionType.QueuedConnection)
        except Exception:
            pass

    threading.Thread(target=_work, name="melodi-update-check", daemon=True).start()


def main() -> int:
    silence.install()
    _redirect_streams()
    # Güncelleme/indirme günlükleri dosyaya gitsin (melodi.log).
    try:
        import logging

        _log_path = DATA_DIR / "melodi.log"
        _log_path.parent.mkdir(parents=True, exist_ok=True)
        _handler = logging.FileHandler(_log_path, encoding="utf-8")
        _handler.setFormatter(logging.Formatter("%(asctime)s %(levelname)s %(name)s: %(message)s"))
        logging.getLogger("melodi.updater").addHandler(_handler)
        logging.getLogger("melodi.updater").setLevel(logging.INFO)
        logging.getLogger("melodi.updater").propagate = False
    except Exception:
        pass
    _set_app_id()
    app = QApplication(sys.argv)
    app.setApplicationName("Melodi")
    app.setStyle("Fusion")
    app.setStyleSheet(_make_style())
    app.setWindowIcon(_app_icon())

    window = MainWindow()
    window._apply_theme()
    window.show()
    # Açılışta arka planda sessiz sürüm kontrolü (yt-dlp / spotdl).
    # İnternet yoksa sessizce geçilir; indirme yine de çalışır.
    try:
        threading.Timer(2.0, lambda: _startup_update(window)).start()
    except Exception:
        pass
    QTimer.singleShot(0, lambda: _system_titlebar(window))
    return app.exec()


if __name__ == "__main__":
    raise SystemExit(main())
