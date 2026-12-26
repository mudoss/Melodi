# Melodi

**Melodi** is a desktop **Spotify playlist / album / track downloader** for Windows. Paste a Spotify link, pick
the songs, choose a quality — Melodi fetches them, embeds the album art in the file and files them neatly under
`Downloads / Playlist name / 13 - Track name.mp3`.

It runs in its own window (PySide6), uses the Windows theme, language and accent colour, and needs no account,
API key or subscription.

![Platform](https://img.shields.io/badge/platform-Windows-10%2F11-0078D4)
![Python](https://img.shields.io/badge/python-3.10%2B-3776AB)
![License](https://img.shields.io/badge/license-MIT-green)

## Screenshot

![Melodi](screenshot.png)

## Features

- Reads **playlist, album and single track** links (including `spotify.link` short links).
- Lists the songs with cover art, number, title, artist and duration (covers load in the background).
- **Select what to download** — per-song checkboxes plus *Select all* / *Clear selection*; one button starts.
- **Quality choice** — MP3 320 kbps (default), MP3 192, M4A 256, FLAC, OPUS 160.
- **Album art embedded** in the audio file (no separate image file).
- **Saved as** `Download folder / Playlist name / 13 - Track name.ext`, numbered in playlist order.
- **Skips songs already downloaded.** If a playlist grows from 300 to 310 songs, only the 10 new ones are fetched.
  The record is kept in `data/library.json`; deleting the file (or changing quality) re-downloads.
- **Picks the right source** — prefers lyric / audio / Topic uploads over official music videos; results whose
  length does not match the Spotify duration are filtered out.
- **Language, theme and accent colour** come from Windows; the Windows version (10/11) decides the corner style.
  *Settings > Appearance* can force the Windows 10 or Windows 11 look; the choice is applied and saved at once.
- **Default download folder** is `D:\Müzik` on Windows (or `User\Music` when there is no D: drive); changeable in Settings.
- **Downloads 5 songs at a time**; if the first source fails the next match is tried, and if nothing matches a
  looser search runs a second round. A failing song is retried 3 times; after the playlist ends, one more pass runs
  for the still-missing songs.
- **"Failed songs" panel** at the end shows title, artist and the reason, with a *Retry failed* button.
- Progress, cancel and *Open folder* while downloading; no console windows — ffmpeg and yt-dlp run silently.
- Short notifications in the bottom-right corner for actions.

## Portable EXE (Windows)

If you do not want to install Python, you can build a single-file EXE:

1. Install [Python](https://www.python.org/downloads/) (needed once, to build the EXE).
2. Double-click **`build_exe.bat`**.
3. After 3–10 minutes `dist\Melodi.exe` is ready.

Copy that single file anywhere, even to another PC, and double-click it. Nothing else has to be installed —
everything it needs is inside the EXE.

On first start the EXE extracts its files once to `%LOCALAPPDATA%\Melodi`; later starts run straight from there,
so they are fast. Building a new version refreshes the old files automatically.

Settings and download records are in `%LOCALAPPDATA%\Melodi\data`: `config.json` (settings),
`library.json` (downloaded songs) and `melodi.log` (log). That folder survives updates.

Note: while downloading, the audio converter (ffmpeg) and Deno are downloaded/refreshed in their current
versions, so internet is required. Windows may show an "Unknown publisher" warning on first run —
**More info > Run anyway**.

## Run from source

```bash
pip install -r requirements.txt
python app.py
```

(or `start.bat` on Windows, `start.sh` on Linux/macOS)

## Requirements

- Windows 10 or 11 (64-bit)
- Internet connection
- Python 3.10+ (only for running from source or building the EXE)

## Project layout

| Path | Purpose |
| --- | --- |
| `app.py` | The PySide6 window and app startup |
| `launcher.py` | Single-file EXE bootstrap (extracts to `%LOCALAPPDATA%\Melodi`, starts the app) |
| `server/` | Backend: `spotify_api.py` (link/metadata), `ytpick.py` (source picking), `jobs.py` (download queue), `library.py` (download record), `config.py` (settings), `notify.py` (notifications), `silence.py` (no console windows), `updater.py` (yt-dlp / Deno refresh) |
| `build_exe.bat`, `build_payload.py` | Single-file EXE build |
| `requirements.txt`, `icon.ico`, `icon.png` | Dependencies, icons |

## Credits

- [spotdl](https://github.com/spotDL/spotify-downloader) and [yt-dlp](https://github.com/yt-dlp/yt-dlp) do the heavy lifting.

## License

[MIT](LICENSE) — free to use, modify and redistribute.
