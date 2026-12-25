# Tuneget+ — Store listing (Snap `tuneget`, update to 1.6.2)

Snap: https://snapcraft.io/tuneget (publisher Mohamed Nasser)
Title: Tuneget+
Summary: Download YouTube & Spotify — preview, pick quality, done

## English description (the listing is English-only)
Tuneget+ downloads YouTube videos and playlists and Spotify playlists with a
premium app window and a full terminal.

Paste links and preview exactly what will be fetched — real thumbnails,
every playlist item with title, channel and duration — then pick video
quality or audio only (mp3, m4a, opus), choose the folder, done.

- Queue: pause, resume, cancel, retry, schedule, speed limit; survives restarts
- SponsorBlock, subtitle language picker, chapters, trim a section
- Exact format table (resolution, fps, codec, size), filename templates, proxy
- Search, import list, channel subscriptions, library, health, self test
- Dark and light themes, keyboard friendly
- Terminal: `tuneget.tg <url>` opens a smart picker (video/audio, quality
  with sizes, format, folder, playlist item selection) — Enter approves;
  `tuneget.tg` alone opens a premium keyboard dashboard;
  `tuneget.tg doctor` checks your setup; `tuneget.tg deps` manages
  dependencies
- Small by design: ffmpeg is NOT bundled in the snap. If you already
  have a current ffmpeg or yt-dlp, Tuneget reuses it and downloads
  nothing again. Otherwise, on first use it asks, then installs a
  verified ffmpeg + ffprobe for your user (in the snap's user data
  folder, no admin) and keeps dependencies up to date automatically in
  the background — never blocking the app or a running download.
  Without ffmpeg, downloads use a pre-merged format. Manage it any
  time in Settings > Dependencies or with `tuneget.tg deps`.

Download only content you have the right to download.

## Screenshots (in order)
1. tuneget-app/docs/download_dark.png — download + playlist preview
2. tuneget-app/docs/preview_dark.png — preview thumbnails
3. tuneget-app/docs/library_dark.png — library
4. tuneget-app/docs/settings_dark.png — settings & health
5. tuneget-app/docs/download_light.png — light theme
Icon: tuneget-app/assets/tuneget-icon-512.png (512x512, graphite #131417 +
amber #e8a33d + play #f2f0ea — option 1, do not replace)

## Publish steps (Mohamed's Snapcraft account)
1. CI builds the 1.6.2 snap artifact (package.yml) for amd64 + arm64 — or
   build locally: `snapcraft` in repo root.
2. Upload and release to latest/stable (Snapcraft web UI or
   `snapcraft upload --release=stable tuneget_1.6.2_<arch>.snap`).
3. Listing tab: paste title/summary/description above, keep the icon and
   screenshots, save. Listing text stays English-only.

> Gate: upload only the 1.6.2 snap built from `main` after this change
> lands. Do NOT promote a 1.4.1/1.5.0 build — those bundle ffmpeg inside the
> snap, which 1.6.0 deliberately removes (kept in 1.6.2). Verify the built snap contains
> no ffmpeg/ffprobe binary before releasing.

> 1.6.2 gate (blank-window fix): after installing the new snap, the
> desktop window must open with the full UI (no blank/black window, no
> portal error line), `tuneget.tg doctor` must pass, and a best-quality
> download must complete. The snap must plug `network-status` and
> contain no ffmpeg/ffprobe binary.
