# Changelog

## 1.7.8 — 2026-12-26 (collapsible playlists, organized queue)
- **Every playlist is one collapsible group** in the queue, desktop
  and Android, YouTube and Spotify alike: cover, name, done/total,
  downloading/waiting/failed pills and the overall percentage stay
  visible while folded; expanding shows every video/track inside,
  numbered, each with its own thumbnail, progress bar, speed and ETA.
- Queue toolbar with All / Active / Done / Failed filters and
  Expand all / Collapse all. Large playlists (over 8 items) and
  finished playlists start folded; your fold choices are remembered.
- Android: YouTube playlist downloads now keep each video's real
  title and thumbnail and group under the playlist name (before,
  every item carried the playlist title in a flat list).
- Desktop jobs carry thumbnails from the playlist entries, so the
  queue looks like the playlist you picked.

## 1.7.7 — 2026-12-26 (Spotify tab, playlist folders)
- **Dedicated Spotify tab** on desktop and Android, separate from the
  YouTube Download tab; Spotify links pasted, dropped or shared route
  there automatically.
- **Storage first**: choose the base folder before adding links; it is
  saved, shown first, and changeable anytime (desktop folder picker;
  Android system folder picker with a Downloads/Tuneget fallback that
  never loses a finished file).
- **Many playlists at once**: paste multiple playlist/album/track
  links, preview cover, title and track count, then download all.
  Each playlist is organized automatically into its own subfolder
  named after the playlist; the folder name is editable per playlist
  before downloading and **while downloading** (remaining tracks land
  in the renamed folder, finished files move, collisions get a
  suffix instead of merging, path traversal is sanitized).
- Desktop keeps using the external spotdl (consent/install state shown
  in the tab); Android matches tracks on-device with yt-dlp.

## 1.7.6 — 2026-12-26 (in-app updates, notifications, Android widget)
- **Update Tuneget from inside the app** (desktop + Android): checks
  the latest GitHub Release on launch and on a configurable interval
  (daily by default, hourly to weekly or off), with a premium update
  card/modal — new version, release notes, download size, Update now /
  Later / Skip this version, in-app download progress with cancel,
  then Install / restart. Distinct from dependency updates, which keep
  their own tab and controls.
- **Notification outside the app** when a version is ready (desktop +
  Android); tapping it opens the app straight on the update screen.
  Outside Snap the existing system timer also checks while Tuneget is
  closed; inside strict Snap checks run on launch/while open and
  Settings says so plainly. Android checks on launch plus a daily
  background check (Android may defer it).
- Honest install per platform: Snap shows `sudo snap refresh tuneget`
  guidance (Snap refreshes itself — no fake install), Windows
  downloads `tuneget.exe` + `tg.exe` together and explains replacing
  the running files, Linux downloads the `.deb`/AppImage/binary and
  opens it, Android downloads the APK inside the app and hands it to
  the Android package installer (with the install-apps permission
  step when Android asks). SHA-256 is verified when GitHub provides a
  digest. Offline checks are silent and use the cached result.
- CLI: `tg update check|download|status` (`--json` supported);
  `tg doctor` mentions a cached available app update.
- Android home-screen **widget**: paste a link, search, and see the
  queue status; tapping opens Tuneget on the matching screen. The
  widget status updates as downloads progress/finish.
- Windows terminal parity: the ready-made Windows build now ships
  `tg.exe` next to `tuneget.exe` (Linux: `tg` next to `tuneget`), both
  built from the same entry point and version, so the full terminal —
  smart picker, dashboard, `doctor`, downloads — works from PowerShell
  and CMD exactly as on Linux. CI and the release workflow smoke-test
  `tg --version` and `tg doctor` on Windows and Linux.

## 1.7.5 — 2026-12-25 (themes, tabbed Settings, update notifications)
- Appearance: six premium themes (Graphite, Paper, Midnight, Forest,
  Plum, Sand) plus a custom accent color (swatches or any color) and
  corner style. Choosing a theme/accent recolors every surface —
  sidebar, cards, queue, dialogs — and is remembered.
- Settings now has tabs: Appearance, Dependencies, Health & self
  test, Advanced. The sidebar no longer duplicates the Engine status
  (one compact status line that opens Dependencies), has no empty
  void (the queue panel stretches and lists active downloads), and
  long labels/paths ellipsize instead of overflowing the sidebar or
  the top strip at narrow widths.
- Dependency update notifications: configurable check interval
  (hourly to weekly, daily by default, or off), an in-app banner and
  sidebar badge, and a desktop notification whose click opens
  Settings > Dependencies (and starts the update). Outside Snap a
  systemd user timer / LaunchAgent / Task Scheduler task checks even
  when Tuneget is closed (`tg deps check-notify`,
  `--check-interval-hours`, `--notify/--no-notify`,
  `--background/--no-background`). Inside strict Snap no user-session
  background service can be registered from the sandbox, so checks
  run on launch and while the window is open — Settings says so
  plainly.
- spotdl/rich install hardening: installs are serialized (two at once
  could corrupt each other's staging folder), staging folders are
  unique per thread, pip downloads retry once with pip-level retries,
  wheel verification retries flaky PyPI requests and reports
  progress, import checks bypass stale probe caches, a managed rich
  must actually import to count as installed, failures show the real
  pip error lines and are logged to `deps/install.log`. A system /
  corporate CA bundle (`SSL_CERT_FILE`) is honoured by pip and by the
  spotdl worker, whose bundled certifi otherwise fails behind a proxy
  with a private CA.
- Cookie-fallback retry (once without cookies) verified included.
  Icon (graphite/amber), external heavy libraries, own desktop
  window, blank-window fix (network-status plug, dummy GIO proxy
  resolver, no_proxy) and icon-launch fix (Exec=tuneget) unchanged.

## 1.7.4 — 2026-12-25 (dense premium layout, no empty voids)
- The window now fills itself at any size: content widens from a narrow
  1060px column to the full width (max 1480px), the Queue stretches to
  the bottom of the window and scrolls inside its own panel, Search
  results and Library lists do the same, and empty states sit centred
  inside their panel instead of leaving a dead band under the page.
  Settings becomes a dense two-column grid (Dependencies full width)
  instead of one narrow column. The sidebar gains live Engine status
  (ffmpeg / yt-dlp / spotdl + save folder), a Queue summary and a
  Shortcuts box, so it is no longer mostly empty. Verified with real
  screenshots of all four tabs at 1600x1000 (dark + light) and
  1280x800 / 900x800: content reaches the window bottom, no clipping.
- No feature removed or moved out of reach; every control is where it
  was. Icon, external heavy libraries, own desktop window,
  blank-window fix (network-status plug, dummy GIO proxy resolver,
  no_proxy) and icon-launch fix (Exec=tuneget) unchanged.

## 1.7.3 — 2026-12-25 (smaller dependency install, honest Snap sizes)
- ffprobe is optional and no longer installed by default. Audit: no
  Tuneget feature used it — merging, mp3/m4a/opus, chapters (embed and
  split), subtitles/metadata embedding, SponsorBlock and Spotify run
  on ffmpeg alone, and the self test now reads chapters back with
  ffmpeg itself. The managed install extracts ffmpeg only, so the
  installed size halves: measured on the pinned archives (SHA-256
  verified) Linux x64 ~65 MB download / ~181 MB installed (was
  ~361 MB for the pair), Linux arm64 ~55 / ~137 MB, Windows x64
  ~206 / ~173 MB, Windows arm64 ~147 / ~101 MB. The download archive
  is unchanged (it is the verified upstream build; the binary is
  already stripped, so there is no further shrink without dropping
  codecs). A missing ffprobe never prompts or downloads anything; an
  existing ffprobe is still paired automatically, a managed one can be
  added explicitly (`tg deps install ffprobe` / Settings) and survives
  updates, and a managed copy left by older versions can be removed in
  Settings to free ~180 MB. Rollback copies keep ffmpeg only.
- Honest first-run dialog and docs: inside Snap the sandbox cannot run
  host copies such as /usr/bin/ffmpeg, so verified copies are installed
  in the Snap user data folder; outside Snap existing copies are
  reused. The dialog now shows per-item and total one-time download
  sizes, the exact installed size and folder, and that ffprobe is not
  installed. README, store listing and DEPENDENCIES.md no longer claim
  host-copy reuse inside Snap.
- No feature removed. Icon, external heavy libraries, own desktop
  window, blank-window fix (network-status plug, dummy GIO proxy
  resolver, no_proxy) and icon-launch fix (Exec=tuneget) unchanged.

## 1.7.2 — 2026-12-25 (icon launch fix)
- Clicking the Tuneget icon did nothing while `tuneget.tg` worked.
  Root cause: the Snap desktop file said `Exec=tuneget ui`; snapd
  rewrites that to `/snap/bin/tuneget` keeping the `ui` argument, and
  the app command already is `bin/tuneget ui`, so the CLI received
  `ui ui`, argparse exited, and `Terminal=false` hid the error.
  The desktop `Exec` is now exactly `tuneget`, the CLI also collapses
  a duplicated leading `ui`, and the Snap build fails if either
  regresses.
- The Snap cleanup now protects every GI typelib (Gtk/WebKit2 plus
  their Gdk/Gio/GLib/Pango/Soup/... dependencies), not only three.
- A desktop-window failure is never silent: it is written to
  `launch.log` in the app data folder and shown as a desktop
  notification with the local address; the browser fallback remains.
- Missing ffmpeg/yt-dlp never block the window: it opens and the
  dependencies are installed from inside the app (Settings >
  Dependencies / first-run consent), as before.
- Full QA fixes from the 1.7.1 pass:
- A finished download could stay in the saved queue and download again
  on the next run; the queue is now persisted before a job shows as
  done, and restoring the queue skips jobs already in history.
- `tuneget selftest` asked YouTube for a pre-merged "worst" format
  that many videos no longer offer; it now merges the smallest split
  formats. The no-ffmpeg fallback likewise falls back to video-only
  instead of failing with "format not available".
- MP4 downloads prefer H.264 + AAC so files play in Windows Media
  Player and QuickTime, not only VLC (MKV keeps any codec).
- `tg deps check` no longer calls a missing spotdl/rich/yt-dlp
  "up to date"; it says "not installed" with the install command.
- `tg preview` exits non-zero when every link failed, matching
  `--json`; an ffmpeg failure hint now suggests `tg retry` instead
  of reinstalling ffmpeg when ffmpeg already ran.
- Pause/resume now work for scheduled jobs; a failed Spotify
  download reports spotdl's actual error instead of a generic
  "no match found"; the Search tab has a proper empty state.

## 1.7.1 — 2026-12-25 (small Snap: deduplicate the GNOME runtime)
- The Snap was 153 MB even though ffmpeg, yt-dlp, spotdl and rich are
  external: `stage-packages` (python3-gi, GTK 3, WebKit2GTK 4.1)
  dragged copies of WebKitGTK/JavaScriptCore/GTK/GLib/GStreamer/ICU
  into the snap, while the Snapcraft gnome extension already mounts
  gnome-46-2404 (which contains WebKit2GTK 4.1), gtk-common-themes
  and mesa-2404 as content snaps on the core24 base.
- Added the official Snapcraft cleanup part: every primed file that
  already exists in core24 / gnome-46-2404 / gtk-common-themes /
  mesa-2404 is removed from this snap and provided by the content
  snaps at runtime. The app itself, pywebview, the PyGObject package,
  the Gtk/WebKit/JavaScriptCore typelibs, the desktop file, the
  option-1 icon and the entry points are explicitly protected, and
  the build fails if cleanup ever removes them or if ffmpeg/ffprobe/
  spotdl/yt_dlp/rich ever sneak back in.
- Pruned data the local-UI window never uses: GStreamer plugins (no
  media playback in the window; downloads use external ffmpeg),
  hunspell/myspell dictionaries, sounds, themes and stock icon trees
  (provided by the content snaps), docs/headers/pkgconfig, and unused
  Python stdlib pieces (test/idlelib/tkinter/turtledemo/lib2to3).
- `compression: xz` for the smallest squashfs.
- Nothing else changes: the native desktop window stays (no browser
  fallback), the 1.6.2 blank-window fix is untouched
  (`network-status` plug, dummy GIO proxy resolver, `no_proxy` for
  localhost), external dependencies are still reused and auto-updated
  in the background, and the icon is unchanged.
- The cleanup part itself fails the build if ffmpeg/ffprobe/
  spotdl/yt_dlp/rich are present in the prime tree; the publish gate
  in packaging/store-listing.md covers size and `network-status`.

## 1.7.0 — 2026-12-25 (nothing bundled: spotdl, yt-dlp and rich external too)
- The package is now truly small: ffmpeg, yt-dlp, spotdl and rich are
  ALL external. The bundled vendor tree drops from ~71 MB to ~2 MB
  (only pywebview + bottle/proxy_tools remain, because pywebview is
  the desktop window that shows the consent dialog itself).
- spotdl: consent on first Spotify use (Install now / Later, Later
  remembered, `-y`/`--json-events`/pipes are not consent). An existing
  working spotdl (pip/pipx/system, probed by really importing it) is
  reused — newest wins, ties prefer yours, `TUNEGET_SPOTDL` wins
  outright. Otherwise pinned spotdl is installed for the user from
  PyPI: every wheel SHA-256-verified against PyPI, installed offline
  from the verified wheels, pruned, import-tested, atomically swapped
  with rollback, auto-updated in the background. It runs in its own
  subprocess under a real Python 3.11+ (Windows .exe without Python:
  the official python.org embeddable runtime, pinned + hashed, is
  offered in the same consent). Without spotdl, Spotify preview still
  works and downloads show a clear install/repair state; YouTube and
  local features keep working.
- yt-dlp: the bundled baseline is gone; existing copies are reused,
  otherwise it is installed for the user after the first consent.
- rich: external too; without it the CLI is plain text, the dashboard
  offers to install it.
- `tg deps status|install|update|check` and Settings > Dependencies
  now cover spotdl and rich (version/source/path/last check/auto-update);
  `tg deps install spotdl|rich|yt-dlp|ffmpeg|all` installs one piece.
- Packaging guard: the build fails if spotdl/yt-dlp/rich ever sneaks
  back into the vendor tree; the snap primes them out as a second guard.

## 1.6.2 — 2026-12-25 (fix: blank desktop window in the Snap)
- The Snap window no longer opens blank/black with a tiny
  `GDBus.Error:org.freedesktop.portal.Error.NotAllowed` line. Root
  cause: the Snapcraft gnome extension enables GTK portals, so
  WebKit/GLib ask xdg-desktop-portal about network/proxy before
  loading even the local `http://127.0.0.1:8765` UI, and the portal
  refuses sandboxed apps without a connected `network-status` plug.
  The snap now plugs `network-status`, sets the dummy GIO proxy
  resolver for the desktop app (the window only loads the local UI;
  thumbnails are proxied by the local server) and pins `no_proxy`
  for localhost; the app applies the same hardening itself when it
  detects it is running in a snap.
- The window is never silently blank again: the local server is
  checked before the window opens, a graphite/amber starting screen
  shows while it comes up, and any remaining load failure shows a
  clear error screen with Retry and Open in browser. If the usual
  port is busy (an older Tuneget still running), a free local port
  is used instead of failing to open.
- No dependency changes: ffmpeg/yt-dlp stay external, existing copies
  are reused, background updates and `tg` are unchanged.

## 1.6.1 — 2026-12-24 (reuse existing dependencies, background updates)
- An existing dependency is never downloaded again: a runnable system /
  custom ffmpeg+ffprobe and a current system yt-dlp are reused as-is
  (newest runnable copy wins, version compared for real; a working copy
  with an unparseable version is used, never force-replaced). Only a
  genuinely old copy (ffmpeg older than 6.0, a stale autobuild, an
  older yt-dlp than the newest wheel) or a missing ffprobe gets a
  managed update — after first consent / with auto-update on, or via
  `tg deps update`. No consent prompt when a working copy exists.
- Dependency updates are premium-background: checking, downloading and
  staging run in a background thread while the app and downloads keep
  working; if a download is using ffmpeg, the verified update waits
  staged and swaps atomically only when idle (yt-dlp activates on next
  start). Settings → Dependencies and `tg deps status` show a calm
  checking / downloading % / ready / updated / failed state; a failed
  background update leaves the working copy untouched.

## 1.6.0 — 2026-12-24 (external dependencies, small package)
- ffmpeg/ffprobe are no longer bundled in the Snap (the 1.4.1 static copy
  is removed) nor required by the .deb (now only Recommends). Tuneget
  stays small: on first need it asks the user, then installs a verified
  ffmpeg + ffprobe into the user's own data folder (Snap user data under
  strict confinement; XDG / %LOCALAPPDATA% / Application Support
  elsewhere), or uses an existing system/custom ffmpeg. No admin/sudo,
  no silent first download.
- Managed dependencies update automatically after that first consent:
  checked at most once a day in the background, never during a download,
  SHA-256 verified (yt-dlp/FFmpeg-Builds digests, PyPI wheel hashes),
  staged and swapped atomically with the previous copy kept for rollback.
  yt-dlp gets a user-managed, auto-updated copy from PyPI on top of the
  small bundled baseline; spotdl stays a bundled library (native tree).
- New `tg deps status|install|update|check`, Dependencies card in
  Settings & health (status, version, source, last check, auto-update
  toggle, manual update, use-existing-ffmpeg), first-run consent dialog,
  and honest fallback: without ffmpeg, video uses a pre-merged format
  and audio keeps its original format, with a clear warning and fix.
- `tg doctor` now reports ffmpeg version/source/path and dependency
  auto-update state.

## 1.5.0 — 2026-12-24 (desktop window)
- Tuneget now opens in its own native desktop window (pywebview:
  GTK/WebKit on Linux, WebView2 on Windows) with the Tuneget icon and
  title — no browser tab, no address bar. `tuneget ui --browser` opens
  the browser instead; if no desktop backend exists it falls back to
  the browser automatically with a clear message.

## 1.4.1 — 2026-12-24 (Snap ffmpeg fix)
- Fix Best-quality downloads failing in the Snap with "You have requested
  merging of multiple formats but ffmpeg is not installed": the Ubuntu
  ffmpeg staged into the Snap (with its SDL/GL/Pulse/X11 library tree)
  could be found on PATH but not actually run under strict confinement,
  and yt-dlp aborts the merge in that case.
- The Snap now bundles a static ffmpeg + ffprobe (yt-dlp/FFmpeg-Builds,
  pinned + checksum-verified) at $SNAP/usr/bin instead of staging the
  Ubuntu ffmpeg package tree; the Snap also gets smaller.
- Tuneget resolves ffmpeg explicitly (TUNEGET_FFMPEG, then the Snap-bundled
  copy, then PATH), verifies it actually runs (`ffmpeg -version`) before
  requesting merged formats, and passes its directory to yt-dlp as
  ffmpeg_location (also to spotdl) so merging never depends on PATH.
  If no runnable ffmpeg exists, downloads fall back to pre-merged formats
  instead of aborting, and `tg doctor` reports the truth.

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
