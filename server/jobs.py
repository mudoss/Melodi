"""İndirme kuyruğu: şarkıları tek tek indirir, durumu arayüze bildirir."""

from __future__ import annotations

import queue
import re
import threading
import time
import uuid
from pathlib import Path
from typing import Any, Dict, List, Optional

from . import library
from . import spotify_api as sp
from . import ytpick
from .config import DATA_DIR, QUALITIES

__all__ = [
    "manager",
    "Job",
    "ffmpeg_path",
    "deno_path",
    "ffmpeg_cached",
    "deno_cached",
    "ensure_runtime",
    "hot_update",
    "check_all",
    "update_status",
    "ensure_updated_packages",
]

# Aynı anda indirilen şarkı sayısı.
PARALLEL_DOWNLOADS = 5

# Bir şarkı hata verirse en fazla bu kadar denenir.
MAX_TRIES = 3

# Ses kaynağı sırası: önce YouTube Music, olmazsa YouTube. SoundCloud
# yedek olarak en sonda tutulur (kalitesi ve eşleşmesi zayıf olabilir).
AUDIO_PROVIDERS = ["youtube-music", "youtube"]
AUDIO_PROVIDER_LABELS = {
    "youtube-music": "YouTube Music",
    "youtube": "YouTube",
    "soundcloud": "SoundCloud",
    "bandcamp": "Bandcamp",
    "piped": "Piped",
}

_UNSAFE = re.compile(r'[<>:"/\\|?*\x00-\x1f]')

# Windows'un dosya adı olarak kabul etmediği adlar.
_RESERVED = {
    "con", "prn", "aux", "nul",
    *(f"com{number}" for number in range(1, 10)),
    *(f"lpt{number}" for number in range(1, 10)),
}


def _safe_name(text: str, fallback: str = "Indirme") -> str:
    name = _UNSAFE.sub("", (text or "").strip()).strip(" .")
    if name.split(".")[0].strip().lower() in _RESERVED:
        name = f"_{name}"
    return name[:120] or fallback


def _log(message: str) -> None:
    """Güncellme ve diğer arka plan mesajlarını mümkünse kaydeder."""

    try:
        import logging

        logging.getLogger("melodi.updater").info(message)
    except Exception:
        pass


def _humanize(error: Optional[str]) -> str:
    """Teknik hata metnini kullanıcının anlayacağı hale getirir."""

    text = (error or "İndirme başarısız.").strip()
    # spotdl hata metninin başına şarkı bağlantısını ekler
    text = re.sub(r"^https://open\.spotify\.com/\S+\s*-\s*", "", text)
    low = text.lower()

    if "video unavailable" in low or "not available" in low:
        return "Seçilen YouTube kaydı açılamıyor (kaldırılmış veya bölge kilitli olabilir)."
    if "sign in to confirm" in low or "not a bot" in low:
        return (
            "YouTube bu bilgisayardan indirmeyi engelliyor (bot koruması). "
            "Program bunu otomatik aşamaz; ağ değişikliği (telefon interneti/hotspot) "
            "veya biraz beklemek gerekir. Şarkı atlandı."
        )
    if "http error 403" in low or "forbidden" in low:
        return "Kaynak sunucu isteği reddetti (403)."
    if "no results found" in low:
        return (
            "Bu şarkı için eşleşme bulunamadı. "
            f"Denenen kaynaklar: {', '.join(AUDIO_PROVIDERS)}."
        )
    if "yt-dlp download error" in low or "yt-dlp failed" in low:
        return (
            "YouTube indirmeyi reddetti. Genellikle bot korumasından olur: "
            "bir süre bekleyip yeniden dene veya VPN'i kapat."
        )

    # spotdl'nin uzun ön ekini kırp
    for prefix in ("AudioProviderError: ", "YT-DLP download error - "):
        text = text.replace(prefix, "")
    return text[:400]


_ffmpeg_lock = threading.Lock()
_ffmpeg: Optional[str] = None
_deno_lock = threading.Lock()
_deno: Optional[str] = None


def ffmpeg_path(auto_install: bool = False) -> Optional[str]:
    """ffmpeg yolunu döndürür; gerekirse spotdl'nin taşınabilir sürümünü indirir."""

    global _ffmpeg
    with _ffmpeg_lock:
        if _ffmpeg:
            return _ffmpeg

        from spotdl.utils.ffmpeg import download_ffmpeg, get_ffmpeg_path

        found = get_ffmpeg_path()
        if found is None and auto_install:
            found = download_ffmpeg()

        _ffmpeg = str(found) if found else None
        return _ffmpeg


def deno_path(auto_install: bool = False) -> Optional[str]:
    """Deno (YouTube için gerekli JavaScript çalıştırıcısı) yolunu döndürür."""

    global _deno
    with _deno_lock:
        if _deno:
            return _deno

        from spotdl.utils.deno import download_deno, get_deno_path

        found = get_deno_path()
        if found is None and auto_install:
            # Yalnızca hiç Deno yokken indir. Her indirmede en günceli çekmek
            # ilk şarkıyı dakikalarca geciktirir; güncelleme işini check_all yapar.
            try:
                found = download_deno()
            except Exception:
                pass

        _deno = str(found) if found else None
        return _deno


def ffmpeg_cached() -> Optional[str]:
    """ffmpeg yolunu döndürür; spotdl'yi yüklemez (açılış hızlı kalsın)."""

    return _ffmpeg


def deno_cached() -> Optional[str]:
    """Deno yolunu döndürür; spotdl'yi yüklemez."""

    return _deno


def ensure_runtime() -> tuple:
    """ffmpeg ve Deno'yu hazırlar.

    ffmpeg/Deno yoksa indirilir; var olan kopya olduğu gibi kullanılır.
    Güncellemeyi check_all yapar (açılış + Ayarlar düğmesi).
    Güncellenmiş yt-dlp/spotdl paketleri de import yoluna eklenir;
    yeni sürümler bir sonraki indirmede kullanılır.
    """

    ensure_updated_packages()

    ffmpeg = ffmpeg_path(auto_install=True)
    # spotdl'nin indiricisi sabit 4.4 sürümünü indirir; check_all ile
    # kurulan güncel BtbN ffmpeg'inin üstüne yazarsa sürüm geri düşer.
    # Bu yüzden tazeleme yalnızca hiç ffmpeg yokken yapılır.
    if not ffmpeg:
        raise RuntimeError("ffmpeg bulunamadı ve indirilemedi.")

    try:
        deno = deno_path(auto_install=True)
    except Exception:
        deno = None

    ffmpeg = _ffmpeg or ffmpeg
    return ffmpeg, deno


def ensure_updated_packages() -> None:
    """Güncellenmiş yt-dlp/spotdl paketlerini import yoluna ekler."""

    try:
        from . import updater

        updater.ensure_updated_packages()
    except Exception:
        pass


def hot_update(log: Optional[Any] = None) -> Dict[str, Any]:
    """yt-dlp ve spotdl'yi en güncel sürüme çeker (veri klasörüne)."""

    from . import updater

    return updater.hot_update(log or _log)


def check_all(log: Optional[Any] = None) -> Dict[str, Any]:
    """Dört aracı kontrol eder: yt-dlp, spotdl, ffmpeg, Deno."""

    from . import updater

    return updater.check_all(log or _log)


def update_status() -> Dict[str, Any]:
    """Güncel sürüm bilgisi: {"yt-dlp": {...}, "spotdl": {...}}"""

    from . import updater

    return updater.update_status()


def _new_downloader(settings: Dict[str, Any]) -> Any:
    """Ayarlarla yeni bir spotdl indiricisi kurar."""

    ensure_updated_packages()
    from spotdl.download.downloader import Downloader

    return Downloader(settings)


def _candidate_urls(song: Any, downloader: Any, limit: int) -> List[Optional[str]]:
    """Şarkı için denenecek adresler (en iyi eşleşme önce).

    limit <= 1 ise spotdl'nin kendi araması kullanılmaz; özel aday listesi
    kurulur. limit > 1 ise önce en iyi, sonra sıradaki eşleşmeler denenir.
    Hiç aday bulunamazsa [None] döner; indirici kendi aramasını yapar ve
    hata metni "No results found" olarak kalır.
    """

    if limit <= 1:
        return [None]

    urls: List[str] = []
    try:
        from spotdl.providers.audio.base import order_results as spot_order

        raw: List[Any] = []
        for provider in getattr(downloader, "audio_providers", []) or []:
            for options in getattr(provider, "GET_RESULTS_OPTS", [{}]) or [{}]:
                try:
                    found = provider.get_results(
                        _search_term(song), **(options or {})
                    )
                except Exception:
                    continue
                for result in found or []:
                    url = str(getattr(result, "url", "") or "")
                    if url and url not in urls:
                        urls.append(url)
                    raw.append(result)
                if urls:
                    break  # ilk kaynak yeterli (youtube-music adayları)
            if urls:
                good = ytpick.strict_results(
                    song,
                    [r for r in raw if str(getattr(r, "url", "") or "") in urls],
                )
                # Aynı adres ham listede iki kez gelebilir; urls tekil.
                # Uzunluk karşılaştırması yerine kümeyle kesişim al:
                # en az bir iyi kayıt varsa o kaynakla yetin.
                good_set = {
                    str(getattr(r, "url", "") or "")
                    for r in good
                    if str(getattr(r, "url", "") or "")
                }
                if good_set:
                    urls = [u for u in urls if u in good_set]
                    break
                # Birinci kaynak yalnızca elenen kayıtlar verdi:
                # ikinci kaynağa da bak (klip asla tek aday kalmasın).
                urls = []
                raw = []

        if not urls:
            return [None]

        # Klip eleme + süre filtresi (ytpick) ve spotdl puanlaması
        filtered = ytpick.filter_results(song, raw)
        if filtered:
            try:
                ranked = spot_order(filtered, song, None)
                ordered = [
                    str(getattr(result, "url", "") or "")
                    for result in ranked
                    if str(getattr(result, "url", "") or "")
                ]
            except Exception:
                ordered = []
            # Puan sıralaması boşsa filtrelenmiş sırayı koru
            pool = ordered or [
                str(getattr(result, "url", "") or "") for result in filtered
            ]
            seen: List[str] = []
            for url in pool:
                if url and url not in seen:
                    seen.append(url)
            urls = seen[:limit]
    except Exception:
        return [None]

    return urls or [None]


def _search_term(song: Any) -> str:
    """spotdl'nin kullandığı arama teriminin aynısı."""

    try:
        from spotdl.utils.formatter import create_song_title

        artists = list(getattr(song, "artists", None) or [])
        name = str(getattr(song, "name", "") or "")
        if artists and name:
            return create_song_title(name, artists).lower()
    except Exception:
        pass
    name = str(getattr(song, "name", "") or "")
    artists = list(getattr(song, "artists", None) or [])
    return f"{name} {' '.join(artists)}".strip()


def _song_with_url(song: Any, url: str) -> Any:
    """download_url'si ayarlanmış şarkı kopyası döndürür.

    spotdl kopya üzerinde çalışır; asıl nesnenin download_url alanı
    kirlenmez, ikinci denemede temiz arama tekrar yapılır.
    """

    import copy as _copy

    clone = _copy.copy(song)
    try:
        clone.download_url = url or None
    except Exception:
        pass
    return clone


class Job:
    """Tek bir indirme işi."""

    def __init__(
        self,
        title: str,
        kind: str,
        folder: Path,
        songs: List[Any],
        quality: str,
        url: str = "",
    ) -> None:
        self.id = uuid.uuid4().hex[:12]
        self.title = title
        self.kind = kind
        self.url = url
        self.folder = folder
        self.songs = songs
        self.quality = quality
        self.status = "queued"
        self.error: Optional[str] = None
        self.current: Optional[str] = None
        self.created = time.time()
        self._cancel = threading.Event()
        self._pause = threading.Event()
        self._lock = threading.Lock()
        self.items: List[Dict[str, Any]] = [
            {
                "track_id": song.song_id,
                "name": song.name,
                "artists": list(song.artists or ([song.artist] if song.artist else [])),
                "cover": sp.hires(song.cover_url) or "",
                "status": "queued",
                "error": None,
                "path": None,
            }
            for song in songs
        ]

    # --- iş parçacığı güvenli yardımcılar ---------------------------------

    def cancel(self) -> None:
        self._cancel.set()

    @property
    def cancelled(self) -> bool:
        return self._cancel.is_set()

    def pause(self) -> None:
        """Yeni şarkı almayı durdurur; süren şarkı biter."""
        self._pause.set()

    def resume(self) -> None:
        self._pause.clear()

    @property
    def paused(self) -> bool:
        return self._pause.is_set() and not self.cancelled

    def set(self, **values: Any) -> None:
        with self._lock:
            for key, value in values.items():
                setattr(self, key, value)

    def set_item(self, index: int, **values: Any) -> None:
        with self._lock:
            if 0 <= index < len(self.items):
                self.items[index].update(values)

    def mark_unfinished(self, message: str, status: str = "error") -> None:
        """Sırada kalan veya inen şarkıları tek duruma çeker."""

        with self._lock:
            for item in self.items:
                if item["status"] in ("queued", "active"):
                    item["status"] = status
                    item["error"] = message

    def snapshot(self) -> Dict[str, Any]:
        with self._lock:
            items = [dict(item) for item in self.items]
            done = sum(1 for item in items if item["status"] in ("done", "skipped"))
            failed = sum(1 for item in items if item["status"] == "error")
            return {
                "id": self.id,
                "title": self.title,
                "kind": self.kind,
                "url": self.url,
                "status": self.status,
                "error": self.error,
                "current": self.current,
                "paused": self.paused,
                "folder": str(self.folder),
                "quality": self.quality,
                "total": len(items),
                "done": done,
                "skipped": sum(1 for item in items if item["status"] == "skipped"),
                "failed": failed,
                "finished": done + failed,
                "items": items,
            }


class Manager:
    """Kuyruğu yöneten tek iş parçacıklı indirici."""

    def __init__(self) -> None:
        self.jobs: Dict[str, Job] = {}
        self._queue: "queue.Queue[str]" = queue.Queue()
        self._lock = threading.Lock()
        self._worker: Optional[threading.Thread] = None

    # --- dış arayüz ------------------------------------------------------

    def start(
        self,
        url: str,
        track_ids: List[str],
        quality: str,
        output_dir: str,
    ) -> Job:
        payload, songs = sp.resolve(url)

        wanted = {str(track_id) for track_id in track_ids}
        chosen = [song for song in songs if song.song_id in wanted] if wanted else list(songs)

        # Aynı şarkı listede iki kez varsa bir kez indirilir. Aksi halde iki
        # iş parçacığı aynı dosyaya aynı anda yazıp dosyayı bozabilir.
        selected: List[Any] = []
        seen: set = set()
        for song in chosen:
            if song.song_id in seen:
                continue
            seen.add(song.song_id)
            selected.append(song)

        if not selected:
            raise sp.ResolveError("İndirilecek şarkı seçilmedi.")

        # Sıra numarası playlistteki sıraya göre olsun ve başına sıfır eklenmesin.
        # spotdl numarayı list_length uzunluğuna tamamlar; 1 verince
        # "13" gibi numaralar olduğu gibi kalır.
        # Seçim yapılsa bile numara playlistteki gerçek sıradır ("13 - ...").
        playlist_numbers: Dict[str, Any] = {}
        for track in payload.get("tracks", []):
            # Aynı şarkı listede iki kez varsa ilk görünümün numarası kalsın;
            # sözlük kurmak ikinciyi yazar ve dosyayı yanlış sırayla adlandırır.
            if track.get("number") and track.get("id") not in playlist_numbers:
                playlist_numbers[track.get("id")] = track.get("number")
        for fallback, song in enumerate(selected, start=1):
            song.list_position = playlist_numbers.get(song.song_id) or fallback
            song.list_length = 1

        quality = quality if quality in QUALITIES else "mp3-320"
        base = Path(output_dir).expanduser() if output_dir else Path.cwd()
        folder = base if payload["type"] == "track" else base / _safe_name(payload["name"])

        job = Job(
            title=payload["name"],
            kind=payload["type"],
            folder=folder,
            songs=selected,
            quality=quality,
            # İnmeyenleri tekrar denerken aynı listeye dönmek için saklanır.
            url=payload.get("url") or url,
        )

        self._prune()
        with self._lock:
            self.jobs[job.id] = job

        self._queue.put(job.id)
        self._ensure_worker()
        return job

    def get(self, job_id: str) -> Optional[Job]:
        with self._lock:
            return self.jobs.get(job_id)

    def _prune(self) -> None:
        """Eski bitmiş işleri siler: uzun kullanımda bellek şişmesin.

        Çalışan bir iş asla silinmez.
        """

        with self._lock:
            finished = [
                job_id
                for job_id, old in self.jobs.items()
                if old.status in ("done", "error", "cancelled")
            ]
            for old_id in finished[:-20]:
                self.jobs.pop(old_id, None)

    # --- iş parçacığı ----------------------------------------------------

    def _ensure_worker(self) -> None:
        with self._lock:
            if self._worker and self._worker.is_alive():
                return
            self._worker = threading.Thread(target=self._loop, name="download-worker", daemon=True)
            self._worker.start()

    def _loop(self) -> None:
        while True:
            job_id = self._queue.get()
            job = self.get(job_id)
            if job is None:
                continue
            if job.cancelled:
                # İptal, başlamadan önce gelirse sıradaki şarkılar "sırada" kalmasın.
                job.mark_unfinished("", status="cancelled")
                job.set(status="cancelled")
                continue
            try:
                self._run(job)
            except Exception as exc:  # beklenmeyen hata: işi bitir
                message = f"Beklenmeyen hata: {exc}"
                job.mark_unfinished(message)
                job.set(status="error", error=message)
            finally:
                job.set(current=None)
                self._prune()

    def _settings(
        self,
        job: Job,
        ffmpeg: str,
        force: bool = False,
        providers: Optional[List[str]] = None,
        filter_results: bool = True,
    ) -> Dict[str, Any]:
        quality = QUALITIES[job.quality]
        audio_format = quality["format"]

        # Dosya adı yalnızca sıra numarası ve şarkı adından oluşur: "13 - Dünyadan Uzak.mp3"
        if job.kind == "album":
            template = "{track-number} - {title}.{output-ext}"
        elif job.kind == "track":
            template = "{title}.{output-ext}"
        else:
            template = "{list-position} - {title}.{output-ext}"

        settings: Dict[str, Any] = {
            "audio_providers": list(providers or AUDIO_PROVIDERS),
            "filter_results": bool(filter_results),
            "lyrics_providers": [],
            "format": audio_format,
            "bitrate": quality["bitrate"],
            "output": str(job.folder / template),
            "overwrite": "force" if force else "skip",
            "threads": 1,
            "simple_tui": True,
            "scan_for_songs": False,
            "print_errors": False,
            "sponsor_block": False,
            "generate_lrc": False,
            "ffmpeg": ffmpeg,
            "log_level": "ERROR",
            "max_filename_length": 120,
        }
        return settings

    def _download_batch(
        self,
        job: Job,
        ffmpeg: str,
        force: bool,
        indices: List[int],
        providers: Optional[List[str]] = None,
        filter_results: bool = True,
        max_candidates: int = 1,
    ) -> List[str]:
        """Şarkıları paralel indirir; hata alanı en fazla MAX_TRIES dener.

        İlk turda her şarkı için tek aday denenir (en iyi eşleşme).
        İkinci turda (son tur) gevşek arama ve birden çok aday denenir:
        ilk adres açılamazsa sonraki adaya geçilir.
        """

        if not indices:
            return []

        # Arama sonuçlarında resmî video klipleri elenir.
        ytpick.install()

        pending: "queue.Queue[int]" = queue.Queue()
        for index in indices:
            pending.put(index)

        tries = {index: 0 for index in indices}
        stop = threading.Event()
        lock = threading.Lock()
        failures: List[str] = []
        active = {"count": 0}

        def show_active() -> None:
            """Arayüzde "3 şarkı indiriliyor…" gibi kısa bir bilgi görünür."""

            if active["count"]:
                job.set(current=f"{active['count']} şarkı indiriliyor…")
            else:
                job.set(current=None)

        def retry_or_fail(index: int, error: Optional[str]) -> None:
            """Hata alan şarkıyı sıraya geri koyar; hak bittiyse hata yazar."""

            with lock:
                tries[index] += 1
                attempt = tries[index]

            message = _humanize(error)
            if attempt < MAX_TRIES and not job.cancelled:
                job.set_item(index, status="queued", error=message)
                job._cancel.wait(1.5)
                if not job.cancelled:
                    pending.put(index)
            else:
                job.set_item(index, status="error", error=message)

        def worker() -> None:
            """Her iş parçacığı kendi indiricisini kullanır (spotdl paylaşılamaz)."""

            try:
                downloader = _new_downloader(
                    self._settings(
                        job, ffmpeg, force,
                        providers=providers, filter_results=filter_results,
                    )
                )
            except Exception as exc:
                with lock:
                    failures.append(f"İndirici başlatılamadı: {exc}")
                stop.set()
                return

            try:
                while not stop.is_set() and not job.cancelled:
                    # Duraklatıldıysa yeni şarkı alma; süren şarkı bitince bekle.
                    while job.paused and not job.cancelled:
                        job._cancel.wait(0.2)
                    if job.cancelled:
                        return
                    try:
                        index = pending.get_nowait()
                    except queue.Empty:
                        return

                    song = job.songs[index]
                    job.set_item(index, status="active")
                    with lock:
                        active["count"] += 1
                        show_active()

                    error: Optional[str] = None
                    last_error: Optional[str] = None
                    path: Optional[Path] = None
                    candidates = _candidate_urls(song, downloader, max_candidates)
                    # Adaylar sondan başa: son turda en iyi eşleşme değil,
                    # farklı kayıtlar denensin.
                    for position, url in enumerate(candidates):
                        if job.cancelled:
                            break
                        # Asla gerçek şarkı nesnesini verme: spotdl download_url'u
                        # nesnenin üstüne yazar; ölü adres şarkıda kalır, son tur
                        # aynı ölü adresi tekrar dener.
                        attempt_song = _song_with_url(song, url)
                        attempt_song.download_url = url  # None da olabilir
                        try:
                            try:
                                downloader.errors.clear()
                            except Exception:
                                pass
                            _, path = downloader.download_song(attempt_song)
                        except Exception as exc:
                            error = str(exc)
                            path = None
                        if path is not None:
                            break
                        if error is None and downloader.errors:
                            error = str(downloader.errors[-1])
                        if position + 1 < len(candidates):
                            last_error = error  # sonraki aday denenecek
                            error = None
                    if not candidates:
                        error = error or last_error or "No results found for song"

                    if path is None:
                        retry_or_fail(index, error)
                    else:
                        try:
                            library.remember(job.folder, song.song_id, job.quality, path.name)
                        except Exception:
                            # Kayıt yazılamazsa şarkı yine de inmiş sayılır;
                            # işçi parçacığı ölürse kalan şarkılar takılı kalır.
                            pass
                        # spotdl kapak görselini ses dosyasının içine gömer; ayrı dosya yazılmaz.
                        job.set_item(index, status="done", path=str(path), error=None)

                    with lock:
                        active["count"] -= 1
                        show_active()
            finally:
                try:
                    downloader.loop.close()
                except Exception:
                    pass

        workers = [
            threading.Thread(target=worker, name=f"download-{index}", daemon=True)
            for index in range(min(PARALLEL_DOWNLOADS, len(indices)))
        ]
        for worker_thread in workers:
            worker_thread.start()
        for worker_thread in workers:
            worker_thread.join()

        return failures

    def _run(self, job: Job) -> None:
        job.set(status="running", current="Daha önce inen şarkılar kontrol ediliyor…")
        try:
            job.folder.mkdir(parents=True, exist_ok=True)
        except OSError as exc:
            # Şarkılar "Sırada"da takılı kalmasın; hepsi hatalı sayılır.
            message = f"İndirme klasörü oluşturulamadı: {exc}"
            job.mark_unfinished(message)
            job.set(status="error", error=message)
            return

        # Daha önce inen şarkı tekrar inmez; yalnızca yeni şarkılar sıraya girer.
        song_ids = [song.song_id for song in job.songs]
        done_before = library.existing_files(job.folder, job.quality, song_ids)
        # Kalite değiştiyse eski dosya atlanmaz, seçilen kalitede yeniden iner.
        force = library.quality_changed(job.folder, job.quality, song_ids)

        pending_indices: List[int] = []
        for index, song in enumerate(job.songs):
            name = done_before.get(song.song_id)
            if name:
                job.set_item(index, status="skipped", path=str(job.folder / name), error=None)
                continue
            pending_indices.append(index)

        if not pending_indices:
            # Yeni şarkı yok: ses araçlarını boşuna indirme.
            job.set(status="done", current=None)
            return

        job.set(current="Ses araçları hazırlanıyor…")
        try:
            ffmpeg, _deno = ensure_runtime()
        except Exception as exc:
            message = f"Ses araçları kurulamadı: {exc}"
            job.mark_unfinished(message)
            job.set(status="error", error=message)
            return

        job.set(current=None)

        failures = self._download_batch(job, ffmpeg, force, pending_indices)

        if failures:
            # İndirici hiç kurulamadıysa kalan şarkılar sonsuza kadar "sırada" kalmasın.
            job.mark_unfinished(_humanize(failures[0]))

        if job.cancelled:
            job.mark_unfinished("", status="cancelled")
            job.set(status="cancelled", current=None)
            return

        # İlk tur bitti: hâlâ inmeyen şarkılar için son bir tur daha.
        retry = [
            index
            for index, item in enumerate(job.snapshot()["items"])
            if item["status"] == "error"
        ]
        if retry and not failures:
            job.set(current=f"{len(retry)} şarkı yeniden denenecek…")
            for index in retry:
                job.set_item(index, status="queued", error=None)
            # Son tur: filtre kapalı (daha çok aday), birden çok adres denenir.
            self._download_batch(
                job, ffmpeg, force, retry,
                providers=AUDIO_PROVIDERS,
                filter_results=False,
                max_candidates=3,
            )

            if job.cancelled:
                job.mark_unfinished("", status="cancelled")
                job.set(status="cancelled", current=None)
                return

        job.set(current=None)

        snapshot = job.snapshot()
        if snapshot["done"] == 0:
            first_error = next(
                (item["error"] for item in snapshot["items"] if item.get("error")), None
            )
            job.set(
                status="error",
                error=f"Hiçbir şarkı indirilemedi. {first_error}" if first_error else "Hiçbir şarkı indirilemedi. Bağlantıyı ve interneti kontrol et.",
            )
        elif snapshot["failed"]:
            job.set(status="done", error=f"{snapshot['failed']} şarkı indirilemedi.")
        else:
            job.set(status="done")


manager = Manager()
