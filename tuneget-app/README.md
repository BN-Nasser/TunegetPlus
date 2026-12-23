<p align="center"><img src="tuneget-app/assets/tuneget-icon-512.png" width="112" alt="Tuneget"></p>
<h1 align="center">Tuneget</h1>
<p align="center"><b>Download YouTube videos and playlists, and Spotify playlists — with a proper app window and a full terminal.</b><br>
Paste links, preview exactly what will be fetched (thumbnails included), pick quality or audio only, choose the folder, done.</p>

<p align="center"><img src="tuneget-app/docs/download_dark.png" width="860" alt="Tuneget download screen with playlist preview thumbnails"></p>

## What you get

- **Preview that actually previews**: every link shows its real thumbnail; a playlist shows every video as a YouTube-style list — thumbnail, title, channel, duration — with checkboxes, select all/none and range selection (e.g. `1-10`) before anything downloads.
- **Videos and playlists**: several links at once, best quality down to 240p, exact format table (resolution, fps, codec, size) when you want a specific format, or audio only (mp3, m4a, opus).
- **Spotify**: tracks, albums and public playlists via [spotdl](https://github.com/spotdl/spotify-downloader).
- **A queue that behaves**: pause, resume, cancel, retry, schedule for later, collapsible playlist groups, speed limit, concurrent fragments, and the queue survives restarts. Already-downloaded items are skipped.
- **The extras competitors charge for**: SponsorBlock (remove or mark), subtitle language picker with embedding, chapter markers or split-by-chapter files, trim a section (`01:30-04:00`), filename templates, proxy support, browser-cookies import for bot checks, drag-and-drop links, clipboard link detection, completion notifications, Jellyfin/Plex library refresh.
- **Search, import list, subscriptions** (follow a channel, get new videos), **library**, **health** page and a real **self test**.
- **One engine** for the app window, the terminal, and other apps — see [ENGINE.md](tuneget-app/ENGINE.md) for the JSON contract Rukn uses.
- Dark and light themes, keyboard friendly (`Ctrl+Enter` previews, `Alt+1…4` switches sections).

| Dark | Light |
|---|---|
| <img src="tuneget-app/docs/download_dark.png"> | <img src="tuneget-app/docs/download_light.png"> |
| <img src="tuneget-app/docs/preview_dark.png"> | <img src="tuneget-app/docs/library_dark.png"> |

## Install

Tuneget needs **ffmpeg** (mp3 conversion, merging, subtitles, chapters). Python 3.9+ is needed for every route except the ready-made executable.

### A. Windows or Linux program (no Python)
Open the **Releases** page and download `tuneget.exe` (Windows) or `tuneget` (Linux), built by GitHub Actions.

### B. One command with pip
```
pip install "git+https://github.com/BN-Nasser/TunegetPlus.git#subdirectory=tuneget-app"
tuneget ui
```

### C. From a downloaded folder
Download the code as ZIP, unpack, open `tuneget-app`, then `run.bat` (Windows), `./run.sh` (Linux/macOS) or `pip install .` then `tuneget ui`.

Install ffmpeg: Windows `winget install ffmpeg` · macOS `brew install ffmpeg` · Debian/Ubuntu `sudo apt install ffmpeg`.

## Check it works on your machine
```
tuneget selftest
```
Downloads a tiny public video, a 2-item playlist, an mp3, a subtitle, checks chapter embedding and a Spotify track. Every line says PASS, FAIL or SKIP with the reason. If YouTube answers with a bot check, it tells you to use cookies (`--cookies-from-browser chrome`).

## Terminal
Run `tuneget` with no arguments for the menu; `--help` works on every command.

| Command | What it does |
|---|---|
| `tuneget get URL [URL...]` | Download videos, playlists, Spotify links. `-q 1080`, `-a -f mp3 -b 320`, `-o FOLDER`, `--sponsorblock remove`, `--trim 01:30-04:00`, `--template`, `--proxy`, `--json-events` |
| `tuneget preview URL [URL...]` | Title, kind, item count, chapters — `--json` for apps |
| `tuneget info URL [--json]` | Exact formats, chapters, subtitle languages |
| `tuneget search WORDS [-n 10]` | Search YouTube |
| `tuneget import FILE` | Download every link in a text file |
| `tuneget history` / `subs …` / `health` / `selftest` / `ui` | Library, subscriptions, diagnostics, self test, app window |

## Development
```
cd tuneget-app
pip install -r requirements.txt
python -m unittest discover -s tests -v
python -m tuneget ui
```
Branches: work lands on `development`, CI (tests + Windows/Linux builds) must be green, then it merges to `main`. Releases are tag-driven.

The older Electron experiment under `apps/` and `legacy/` is kept for reference; the shipped program is `tuneget-app/`.

## Licence
MIT — see [LICENSE](LICENSE). Download only content you have the right to download.
