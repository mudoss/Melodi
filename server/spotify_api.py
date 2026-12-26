"""Spotify bağlantılarını çözer: playlist, albüm veya tek şarkı.

Kapak görselleri Spotify'ın kendi görsel sunucusundan (i.scdn.co) alınır ve
mümkün olan en büyük boyuta (640x640) yükseltilir.
"""

from __future__ import annotations

import re
import threading
import time
from concurrent.futures import ThreadPoolExecutor
from typing import TYPE_CHECKING, Any, Dict, List, Optional, Tuple

import requests

if TYPE_CHECKING:  # yalnızca tip için; çalışma anında spotdl yüklenmez
    from spotdl.types.song import Song

__all__ = ["ResolveError", "resolve", "parse_link", "spotify", "hires", "warmup"]


def warmup() -> None:
    """spotdl'yi arka planda yükler; ilk analiz beklemesin."""

    try:
        from spotdl.types.album import Album  # noqa: F401
        from spotdl.utils.spotify import SpotifyClient  # noqa: F401
    except Exception:
        pass


class ResolveError(Exception):
    """Kullanıcıya gösterilebilen anlaşılır hata."""


_LINK_RE = re.compile(
    r"open\.spotify\.com/(?:user/[^/]+/)?(?:intl-[A-Za-z-]+/)?(playlist|album|track|artist)/([A-Za-z0-9]+)",
    re.IGNORECASE,
)
_URI_RE = re.compile(r"^spotify:(playlist|album|track|artist):([A-Za-z0-9]+)(?:\?.*)?$")
# Spotify görsel adresleri: ab67616d + boyut kodu (8 hex) + görsel kimliği (20 hex).
# Boyut kodunu "0000b273" yapınca 640x640 (en büyük) sürüm gelir.
_IMG_SIZE_RE = re.compile(r"(ab67616d)[0-9a-f]{8}([0-9a-f]{20})")

# Kısa tutulur: playlistedeki yeni şarkılar hemen görünsün.
_CACHE_TTL = 60  # saniye
# Aynı anda bellekte tutulan liste sayısı.
_CACHE_SIZE = 5

_lock = threading.Lock()
_client_ready = False
_cover_cache: Dict[str, Optional[str]] = {}
_COVER_CACHE_SIZE = 500
_resolve_cache: Dict[str, Tuple[float, Dict[str, Any], List[Song]]] = {}


def spotify() -> Any:
    """Spotify istemcisini (ücretsiz, anahtarsız mod) bir kez başlatır."""

    global _client_ready
    from spotdl.utils.spotify import SpotifyClient

    with _lock:
        if not _client_ready:
            SpotifyClient.init(None, None, use_official_api=False)
            _client_ready = True
    return SpotifyClient()


def hires(url: Optional[str]) -> Optional[str]:
    """Görsel adresini Spotify'ın en büyük boyutuna çevirir."""

    if not url:
        return url
    return _IMG_SIZE_RE.sub(r"\g<1>0000b273\g<2>", url, count=1)


def parse_link(raw: str) -> Tuple[str, str]:
    """Metni (tür, temiz url) ikilisine çevirir."""

    raw = (raw or "").strip()
    if not raw:
        raise ResolveError("Bağlantı boş. Spotify'dan kopyaladığın bağlantıyı yapıştır.")

    if raw.startswith("spotify:"):
        match = _URI_RE.match(raw)
        if not match:
            raise ResolveError("Bu Spotify bağlantısı anlaşılmadı.")
        return match.group(1), f"https://open.spotify.com/{match.group(1)}/{match.group(2)}"

    if "spotify.link" in raw or "spotify.app.link" in raw:
        try:
            raw = requests.get(raw, timeout=10, allow_redirects=True).url
        except requests.RequestException as exc:
            raise ResolveError(f"Kısa bağlantı açılamadı: {exc}") from exc

    match = _LINK_RE.search(raw)
    if not match:
        raise ResolveError(
            "Bu bir Spotify playlist, albüm veya şarkı bağlantısı değil. "
            "open.spotify.com ile başlayan bağlantıyı yapıştır."
        )

    kind, spotify_id = match.group(1), match.group(2)
    if kind == "artist":
        raise ResolveError(
            "Sanatçı bağlantıları desteklenmiyor. Playlist, albüm veya tek şarkı bağlantısı kullan."
        )
    return kind, f"https://open.spotify.com/{kind}/{spotify_id}"


def _fetch_cover(track_id: str) -> Optional[str]:
    """Tek şarkı için kapak görselini Spotify'dan bulur (önbellekli)."""

    with _lock:
        if track_id in _cover_cache:
            return _cover_cache[track_id]

    cover: Optional[str] = None
    try:
        response = requests.get(
            "https://open.spotify.com/oembed",
            params={"url": f"https://open.spotify.com/track/{track_id}"},
            timeout=8,
        )
        if response.ok:
            cover = hires(response.json().get("thumbnail_url"))
    except Exception:
        cover = None

    with _lock:
        if cover is not None:
            _cover_cache[track_id] = cover
            if len(_cover_cache) > _COVER_CACHE_SIZE:
                for old in list(_cover_cache)[: len(_cover_cache) - _COVER_CACHE_SIZE]:
                    _cover_cache.pop(old, None)
    return cover


def _attach_covers(songs: "List[Song]") -> None:
    """Kapağı olmayan şarkılara Spotify kapağını ekler (paralel)."""

    missing = [song for song in songs if not song.cover_url and song.song_id]
    if not missing:
        return

    with ThreadPoolExecutor(max_workers=12) as pool:
        covers = list(pool.map(_fetch_cover, [song.song_id for song in missing]))

    for song, cover in zip(missing, covers):
        if cover:
            song.cover_url = cover


def _safe_int(value: Any) -> int:
    try:
        return int(float(value))
    except (TypeError, ValueError, OverflowError):
        return 0


def _song_dict(song: "Song") -> Dict[str, Any]:
    return {
        "id": song.song_id,
        "name": song.name,
        "artists": list(song.artists or ([song.artist] if song.artist else [])),
        "artist": song.artist,
        "album": song.album_name or "",
        "duration": _safe_int(song.duration),
        "cover": hires(song.cover_url or "") or "",
        "url": song.url,
        "explicit": bool(song.explicit),
        "number": song.list_position or song.track_number or 0,
    }


def _resolve_playlist(url: str) -> Tuple[Dict[str, Any], "List[Song]"]:
    from spotdl.types.playlist import Playlist

    playlist = Playlist.from_url(url, fetch_songs=False)
    songs = list(playlist.songs)
    _attach_covers(songs)
    payload = {
        "type": "playlist",
        "url": url,
        "name": playlist.name,
        "owner": playlist.author_name or "",
        "description": playlist.description or "",
        "cover": hires(playlist.cover_url) or "",
        "total": len(songs),
        "duration": sum(_safe_int(song.duration) for song in songs),
        "tracks": [_song_dict(song) for song in songs],
    }
    return payload, songs


def _resolve_album(url: str) -> Tuple[Dict[str, Any], "List[Song]"]:
    from spotdl.types.album import Album

    meta, songs = Album.get_metadata(url)
    songs = list(songs)
    _attach_covers(songs)
    first = songs[0] if songs else None
    payload = {
        "type": "album",
        "url": url,
        "name": meta.get("name") or (first.album_name if first else "Albüm"),
        "owner": meta.get("artist") or meta.get("artist_name") or (first.artist if first else ""),
        "description": meta.get("description") or "",
        "cover": hires(meta.get("cover_url")) or (hires(first.cover_url) if first else "") or "",
        "total": len(songs),
        "duration": sum(_safe_int(song.duration) for song in songs),
        "tracks": [_song_dict(song) for song in songs],
    }
    return payload, songs


def _resolve_track(url: str) -> Tuple[Dict[str, Any], "List[Song]"]:
    from spotdl.types.song import Song

    song = Song.from_url(url)
    if not song.cover_url:
        cover = _fetch_cover(song.song_id)
        if cover:
            song.cover_url = cover
    payload = {
        "type": "track",
        "url": url,
        "name": song.name,
        "owner": song.artist,
        "description": " · ".join(part for part in (song.album_name, str(song.year)) if part),
        "cover": hires(song.cover_url) or "",
        "total": 1,
        "duration": _safe_int(song.duration),
        "tracks": [_song_dict(song)],
    }
    return payload, [song]


def resolve(raw: str) -> Tuple[Dict[str, Any], "List[Song]"]:
    """Bağlantıyı çözer; hem arayüz verisini hem indirilecek şarkıları döndürür."""

    kind, url = parse_link(raw)

    with _lock:
        cached = _resolve_cache.get(url)
        if cached and time.time() - cached[0] < _CACHE_TTL:
            # Önbellekten kopya dön: çağıranlar şarkı nesnelerini mutasyona
            # uğratır (list_position vb.); aynı nesneler ikinci işte bozulur.
            import copy as _copy

            return _copy.deepcopy(cached[1]), _copy.deepcopy(cached[2])

    spotify()

    try:
        if kind == "playlist":
            payload, songs = _resolve_playlist(url)
        elif kind == "album":
            payload, songs = _resolve_album(url)
        else:
            payload, songs = _resolve_track(url)
    except ResolveError:
        raise
    except Exception as exc:  # spotdl / ağ hataları
        raise ResolveError(f"Spotify verisi alınamadı: {exc}") from exc

    if not songs:
        raise ResolveError("Bu listede indirilebilir şarkı bulunamadı.")

    with _lock:
        _resolve_cache[url] = (time.time(), payload, songs)
        # Önbellek büyümesin: yalnızca son birkaç liste tutulur.
        if len(_resolve_cache) > _CACHE_SIZE:
            oldest = sorted(_resolve_cache.items(), key=lambda item: item[1][0])
            for old_url, _value in oldest[: len(_resolve_cache) - _CACHE_SIZE]:
                _resolve_cache.pop(old_url, None)

    return payload, songs
