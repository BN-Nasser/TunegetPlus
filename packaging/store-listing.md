# Tuneget+ — Store listing (Snap `tuneget`, update to 1.7.4)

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
- Small by design: ffmpeg, yt-dlp, spotdl and rich are NOT bundled in
  the snap. Inside Snap, the sandbox cannot run host copies such as
  /usr/bin/ffmpeg, so on first use Tuneget asks, then installs verified
  copies for your user in the snap's user data folder (no admin):
  one time, about 70 MB to download on Linux x64 (ffmpeg about 65 MB,
  yt-dlp about 3 MB, rich about 2 MB), with ffmpeg installed at about
  181 MB — ffmpeg only, because ffprobe is optional and no feature
  needs it. Copies are kept up to date automatically in the
  background — never blocking the app or a running download. Outside
  Snap, existing current copies are reused instead. spotdl is asked
  separately on first Spotify use. Without ffmpeg, downloads use a
  pre-merged format. Manage everything any time in Settings >
  Dependencies or with `tuneget.tg deps`.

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
1. CI builds the 1.7.4 snap artifact (package.yml) for amd64 + arm64 — or
   build locally: `snapcraft` in repo root.
2. Check the built size first (CI prints it; 1.7.0 was 153 MB, 1.7.1
   deduplicates the GNOME/WebKit runtime against the content snaps
   and uses xz). Then upload and release to latest/stable for BOTH
   amd64 and arm64 (Snapcraft web UI or
   `snapcraft upload --release=stable tuneget_1.7.4_<arch>.snap`).
3. Listing tab: paste title/summary/description above, keep the icon and
   screenshots, save. Listing text stays English-only.

> Gate: upload only the 1.7.4 snap built from `main` after this change
> lands. Do NOT promote a 1.4.1/1.5.0 build — those bundle ffmpeg inside the
> snap. Verify the built snap contains no ffmpeg/ffprobe binary and no
> spotdl/yt_dlp/rich vendor tree before releasing (1.7.4 gate).

> Blank-window gate (1.6.2 fix, kept in 1.7.4): after installing the new snap, the
> desktop window must open with the full UI (no blank/black window, no
> portal error line), `tuneget.tg doctor` must pass, and a best-quality
> download must complete. The snap must plug `network-status` and
> contain no ffmpeg/ffprobe binary.

> Icon-launch gate (1.7.2 fix, kept in 1.7.4): after installing, clicking the Tuneget icon
> must open the desktop window (not only `tuneget.tg` in a terminal).
> The built snap's desktop file must say exactly `Exec=tuneget` (the
> app command already ends in `ui`), and with ffmpeg/yt-dlp missing
> the window must still open and offer Settings > Dependencies install.
