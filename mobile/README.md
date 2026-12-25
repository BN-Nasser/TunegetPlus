# Tuneget+ Mobile (Android)

Premium Android app for Tuneget+: download YouTube videos, playlists and
audio (and Spotify links through the same engine family) on-device.

- **Engine:** yt-dlp + ffmpeg on the phone (youtubedl-android), updated
  from Settings. Nothing is uploaded.
- **UI:** Capacitor shell with a mobile-first interface — bottom tabs
  (Download / Search / Library / Settings), 6 themes, accent colors,
  English + Arabic (RTL).
- **Features:** paste or share a link from YouTube/Spotify/browser,
  preview with thumbnail, playlist item picker, quality up to 4K,
  audio MP3/M4A/Opus with bitrate, queue with progress/cancel/retry,
  YouTube search, library history, subtitles, SponsorBlock, Wi-Fi only,
  notifications, parallel downloads.
- **Files:** saved to `Downloads/Tuneget`.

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
