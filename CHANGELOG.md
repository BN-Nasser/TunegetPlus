# Changelog

## 1.4.0 — 2026-12-23 (terminal)
- Smart picker by default on a terminal: `tg <link>` + Enter shows video or
  audio, quality with approximate sizes, format (mp4/mkv, mp3/m4a/opus +
  bitrate), output folder, and for playlists every item with count +
  select all/range (`1-5,8`)/individual — Enter approves before anything
  downloads. `-y` / pipes / `--json-events` skip it (scripts, Rukn).
- Premium Rich terminal: `tg <url> -y` downloads with friendly defaults
  (YouTube/Spotify auto-detected), `tuneget <url> --audio mp3`, `--video 1080`,
  `--pick` interactive picker (items, quality, chapters, subtitles, schedule,
  speed limit), clipboard `tg paste`, `tg retry` for missing files /
  unfinished queue, duplicate detection with the existing file path, smart
  naming presets, desktop notification on finish, clear errors with next-step
  hints.
- `tg` alone opens a keyboard dashboard in a terminal (`tg tui`);
  piped output prints help and never hangs. Arabic labels: `--lang ar` or `a`.
- `tg` is the primary command (`tuneget`/`tunegetplus`/`tune` kept as aliases;
  Snap exposes `tuneget.tg`, .deb installs `/usr/bin/tg`).
- Rich tables for preview/search/library/queue/doctor (aliases: history,
  health); NO_COLOR and non-TTY stay plain. `--json` / `--json-events`
  engine contract unchanged.
