# Tuneget+ Mobile (Android)

Premium Android app for Tuneget+: download YouTube videos, playlists and
audio (and Spotify links through the same engine family) on-device.

- **Engine:** yt-dlp + ffmpeg on the phone (youtubedl-android), updated
  from Settings. Nothing is uploaded.
- **UI:** Capacitor shell with a mobile-first interface — bottom tabs
  (Download / Spotify / Search / Library / Settings), 6 themes, accent
  colors, English + Arabic (RTL).
- **Spotify tab:** separate tab; storage/base folder is chosen first
  (default `Downloads/Tuneget`, or any folder via Android's picker,
  saved persistently, changeable anytime), then paste/share many
  playlist/album links. Each playlist automatically downloads into
  its own subfolder named after it; the folder name is editable
  before and while downloading (finished tracks move, queued/active
  tracks follow). Preview (name/cover/track list) comes from
  Spotify's public embed; track audio is matched on-device with
  yt-dlp (spotdl is Python and cannot run on Android).
- **Features:** paste or share a link from YouTube/Spotify/browser,
  preview with thumbnail, playlist item picker, quality up to 4K,
  audio MP3/M4A/Opus with bitrate, queue with progress/cancel/retry,
  YouTube search, library history, subtitles, SponsorBlock, Wi-Fi only,
  notifications, parallel downloads.
- **Files:** saved to the chosen base folder (default `Downloads/Tuneget`), playlists in per-playlist subfolders.
- **In-app update:** checks GitHub Releases on launch and daily in the
  background (Android may defer background checks); a notification
  outside the app opens the update screen, the APK downloads inside
  the app with progress/cancel, then Android's installer takes over
  (allow install-apps once if Android asks). Settings → App update.
- **Widget:** home-screen widget with Paste link, Search and queue
  status; taps open the matching screen (`tuneget://paste|search|queue`).

## Build

Launcher icons and splash screens are generated from the canonical
graphite + amber drawing (they are not committed as PNGs):

```bash
cd mobile
pip install pillow
python3 scripts/generate-assets.py
npm install
npx cap sync android
cd android && gradle assembleDebug   # Gradle 8.2.1, JDK 17
# APK: app/build/outputs/apk/debug/app-debug.apk
```

CI (`.github/workflows/mobile.yml`) builds the APK on every mobile change
and uploads it as the `tuneget-mobile-debug-apk` artifact.

iOS is not built yet: it needs a Mac + Apple signing, and the on-device
yt-dlp/ffmpeg engine route differs there.
