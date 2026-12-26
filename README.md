# Melodi

A desktop **Spotify playlist / album / track downloader** for Windows. Paste a Spotify link, pick the songs, choose a
quality — Melodi fetches them, embeds the album art and files them under
`Downloads / Playlist name / 13 - Track name.mp3`. No account, API key or subscription needed.

![Melodi](screenshot.png)

## Features

- Playlist, album and single-track links (including `spotify.link` short links)
- Song list with cover art; *Select all* / *Clear*; one button starts the download
- Quality: MP3 320 kbps (default), MP3 192, M4A 256, FLAC, OPUS 160
- Album art embedded in the file; skips songs already downloaded (`data/library.json`)
- Prefers lyric / audio / Topic uploads; wrong-length matches are filtered out
- 5 downloads at a time, 3 retries per song, *Failed songs* panel with retry
- Follows the Windows theme, language and accent colour; Windows 10 / Windows 11 style

## Download

Grab **`Melodi.exe`** from the [Releases](https://github.com/mudoss/Melodi/releases) page (single file, extracts to
`%LOCALAPPDATA%\Melodi` on first run). Internet is required while downloading (ffmpeg and Deno are fetched).
Windows may show an "Unknown publisher" warning — *More info > Run anyway*.

## Run from source

```bash
pip install -r requirements.txt
python app.py
```

(`start.bat` on Windows, `start.sh` on Linux/macOS)

## Build the EXE

Double-click `build_exe.bat` (needs Python; takes 3–10 minutes) → `dist\Melodi.exe`.

## Credits

[spotdl](https://github.com/spotDL/spotify-downloader) and [yt-dlp](https://github.com/yt-dlp/yt-dlp) do the heavy lifting.

## License

[MIT](LICENSE)
