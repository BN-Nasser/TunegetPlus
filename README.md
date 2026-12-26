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
- Six themes (Graphite, Paper, Midnight, Forest, Plum, Sand) plus a custom accent color and tabbed Settings (Appearance, Dependencies, Health, Advanced), keyboard friendly (`Ctrl+Enter` previews, `Alt+1…4` switches sections).

| Dark | Light |
|---|---|
| <img src="tuneget-app/docs/download_dark.png"> | <img src="tuneget-app/docs/download_light.png"> |
| <img src="tuneget-app/docs/preview_dark.png"> | <img src="tuneget-app/docs/library_dark.png"> |

## Install

Tuneget stays **small**: **nothing heavy is bundled** — not ffmpeg, not yt-dlp, not spotdl, not rich. Outside Snap (.deb / pip / source / .exe), if you already have current copies, Tuneget reuses them and downloads nothing again. Inside Snap, the sandbox cannot run host copies such as `/usr/bin/ffmpeg`, so Tuneget asks on first use, then installs verified copies for your user in the Snap user data folder (no admin) and keeps them up to date automatically in the background — never blocking the app or a running download. First setup on Linux x64 is a one-time ~70 MB download (ffmpeg ~65 MB + yt-dlp ~3 MB + rich ~2 MB); everything installs to ~199 MB (ffmpeg ~181 MB, ffmpeg only, since ffprobe is optional and no feature needs it). spotdl is asked separately on first Spotify use. Without ffmpeg, downloads still work with a pre-merged format / original audio. Details: [docs/DEPENDENCIES.md](tuneget-app/docs/DEPENDENCIES.md). Python 3.11+ is needed for every route except the ready-made executable.

### A. Windows or Linux program (no Python)
Open the **Releases** page and download `tuneget.exe` **and** `tg.exe` (Windows) or `tuneget` **and** `tg` (Linux), built by GitHub Actions. Keep the two files in the same folder: `tuneget.exe` is the app, `tg.exe` is the full terminal command — the same terminal as on Linux, with every feature (smart picker, dashboard, `doctor`, downloads). In PowerShell or CMD, from that folder:

```powershell
.\tg.exe <link>
.\tg.exe doctor
.\tg.exe
```

Add the folder to your PATH once and plain `tg <link>` works from anywhere in PowerShell/CMD, exactly like Linux.

### B. One command with pip
```
pip install "git+https://github.com/BN-Nasser/TunegetPlus.git#subdirectory=tuneget-app"
tuneget ui
```

### C. From a downloaded folder
Download the code as ZIP, unpack, open `tuneget-app`, then `run.bat` (Windows), `./run.sh` (Linux/macOS) or `pip install .` then `tuneget ui`.

`tuneget ui` opens Tuneget in its own desktop window (icon + title, no browser tab). Prefer the browser? `tuneget ui --browser`.

Prefer a system ffmpeg instead? Windows `winget install ffmpeg` · macOS `brew install ffmpeg` · Debian/Ubuntu `sudo apt install ffmpeg` — outside Snap, Tuneget finds and reuses it automatically (inside Snap the sandbox cannot run it). Manage dependencies any time with `tg deps` or Settings → Dependencies; turn automatic updates off there or with `tg deps --no-auto-update`.

## Check it works on your machine
```
tuneget selftest
```
Downloads a tiny public video, a 2-item playlist, an mp3, a subtitle, checks chapter embedding and a Spotify track. Every line says PASS, FAIL or SKIP with the reason. If YouTube answers with a bot check, it tells you to use cookies (`--cookies-from-browser chrome`).

## Terminal — as simple as spotDL, prettier than both

Just paste a link — `tg` is the command (`tuneget` still works too). On a
terminal, `tg <link>` + Enter opens the smart picker first: video or audio,
quality with approximate sizes, format (mp4/mkv or mp3/m4a/opus + bitrate),
output folder — and for a playlist every video with its count, select
all / a range (`R`, e.g. `1-5,8`) / individual items, then Enter approves
and the download starts. In a hurry? `-y` skips the picker and downloads
with sensible defaults. Metadata + cover + chapter markers are embedded,
files land in `~/Downloads/Tuneget` (changeable in the picker with `o`),
and Tuneget tells you exactly where each file landed:

```bash
tg https://www.youtube.com/watch?v=…          # video, best quality
tg https://open.spotify.com/playlist/…        # Spotify, handled
tg audio https://youtu.be/…                       # audio only, mp3 (or: tg <url> --audio m4a)
tg playlist https://youtube.com/playlist?list=…   # whole playlist, preview first
tg https://youtu.be/… --video 1080             # cap the quality
tg paste                                       # download the link on your clipboard
tg                                                  # premium dashboard (keyboard driven)
```

Already have it? Tuneget says so, with the file path — no silent duplicates.
Something failed or a file went missing? `tg retry` fetches it again.
Every error ends with the next step to try, not a stack trace.

| Command | What it does |
|---|---|
| `tg <url>` | Smart picker: video/audio, quality + sizes, format, folder, playlist items (all/range/pick), Enter approves. `-y` skips it; `--audio mp3` / `--video 1080` preselect |
| `tg paste [-y]` | Detect a YouTube/Spotify link on the clipboard, preview, download |
| `tg preview <url>` | Title, kind, item count, chapters — `--json` for apps |
| `tg search words [--pick]` | Search YouTube; `--pick` downloads the number you choose |
| `tg library` / `history` | What you already have (missing files flagged) |
| `tg queue` | Unfinished queue saved from the last session |
| `tg retry` | Re-download missing files + unfinished queue items |
| `tg doctor` / `health` | ffmpeg, yt-dlp, node, spotdl, GPU, embed defaults |
| `tg update` | Update Tuneget itself: `tg update check\|download\|status` (GitHub Releases) |
| `tg deps` | External dependencies: status · `tg deps install\|update\|check\|check-notify` (ffmpeg, yt-dlp, spotdl, rich — user-installed, auto-updated) |
| `tg tui` | Dashboard: `↑↓/jk` move · `Enter` open · `d` download · `p` preview · `s` search · `l` library · `h` doctor · `v` paste · `r` retry · `a` AR/EN · `?` help · `q` quit |
| `tg get <url> …` | Full power: `--at 03:00` schedule · `--limit 500` KB/s · `--preset clean\|artist-title\|date-title\|channel-title\|numbered` · `--subs en,ar` · `--sponsorblock remove` · `--trim 01:30-04:00` · `--json-events` |

Arabic labels: `tg --lang ar` (or press `a` in the dashboard).
Note: some terminals don't shape Arabic perfectly — that's a terminal
limitation; labels still read fine and URLs/numbers stay left-to-right.
`NO_COLOR=1` or piping output gives clean plain text, no colour codes.
A desktop notification fires when a download finishes (where the OS
supports it; `--no-notify` to silence).

## Updating Tuneget itself

Tuneget updates from inside the app (desktop + Android), separate from
dependency updates:

1. It checks the latest GitHub Release on launch and on a configurable
   interval (Settings → Updates; daily by default).
2. When a version is ready you get a notification outside the app;
   clicking/tapping it opens the update screen.
3. **Update now** downloads inside the app with progress and cancel,
   then **Install / restart** follows the platform step: Snap refreshes
   itself (`sudo snap refresh tuneget`), Windows replaces
   `tuneget.exe` + `tg.exe`, Linux opens the downloaded package,
   Android hands the APK to the Android installer.

Terminal: `tg update check`, `tg update download`, `tg update status`.
A release becomes an in-app update when it carries the platform asset
(`tuneget.exe`/`tg.exe`, `*.deb`/`*.AppImage`/`tuneget`, `*.apk`).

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
