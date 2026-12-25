# External dependencies — small package, user-installed tools

Tuneget is deliberately small. Heavy or fast-moving tools are **not bundled**
into the Snap, the `.deb`, or the Windows `.exe`.

**Existing copies are reused, never downloaded again — outside Snap.**
If a runnable, current ffmpeg or yt-dlp already exists on the machine,
Tuneget uses it as-is — no download, no setup prompt. Only a genuinely
old copy (ffmpeg older than 6.0, an FFmpeg-Builds autobuild older than
the latest autobuild, a yt-dlp older than the newest PyPI wheel) or a
completely missing ffmpeg triggers a download — and then only after
the user agrees (first consent), with auto-update enabled, or via
`tg deps update`. A working copy whose version string cannot be parsed
is used as-is; Tuneget never force-replaces it.

**Inside Snap this cannot work:** strict confinement cannot execute the
host's `/usr/bin/ffmpeg` (or host yt-dlp/spotdl/rich) — the sandbox has
no execute access to host binaries. So the Snap asks on first use and
installs verified copies into the Snap user data folder. That is a
Snap isolation limit, not a Tuneget choice, and the first-run dialog
says so plainly.

**ffprobe is optional (1.7.3).** No Tuneget feature needs it: merging,
mp3/m4a/opus conversion, chapter markers and splitting, embedded
subtitles/metadata, SponsorBlock and Spotify all run on ffmpeg alone,
and the self test reads chapters back with ffmpeg itself. So the
managed install extracts **ffmpeg only** — measured on the pinned
Linux x64 archive: ~65 MB download, ~181 MB installed, instead of
~361 MB for the old ffmpeg+ffprobe pair. An ffprobe that already exists
is still paired and used; a managed one is added only on explicit
request (`tg deps install ffprobe` or Settings > Dependencies), and a
managed copy from older versions can be removed there to free ~180 MB.

When a download is needed, Tuneget asks first, then installs a verified
copy **for that user** (no admin/sudo) and connects to it. After that
first consent, copies are kept up to date automatically **in the
background** (below).

## What lives where, and why

| Dependency | In the package? | How it is obtained | Updates |
|---|---|---|---|
| **ffmpeg only** (measured pinned builds: Linux x64 ~65 MB download / ~181 MB installed; Linux arm64 ~55 / ~137 MB; Windows x64 ~206 / ~173 MB; Windows arm64 ~147 / ~101 MB) | **No** — removed from the Snap in 1.6.0, only `Recommends:` in the `.deb`, never in the `.exe` | Existing system/custom ffmpeg if runnable and current (reused, never re-downloaded); otherwise, after the user agrees, a pinned build from [yt-dlp/FFmpeg-Builds](https://github.com/yt-dlp/FFmpeg-Builds) (the builds yt-dlp recommends), SHA-256 verified | Automatic after consent: latest FFmpeg-Builds release, verified against the SHA-256 digest GitHub publishes for the asset |
| **yt-dlp** (3.2 MB wheel, changes often) | **No** — the bundled baseline was removed in 1.7.0 | An existing current system yt-dlp (pip/pipx/apt/Homebrew) is reused and put first on `sys.path`; only when every existing copy is older (or none exists) is the newest wheel from [PyPI](https://pypi.org/project/yt-dlp/) downloaded after consent, SHA-256 verified, import-tested and installed for the user. Without it, YouTube features show a clear install/repair state | Automatic after consent |
| **spotdl** (~42 MB download) | **No** — external since 1.7.0 | Consent is asked on **first Spotify use** (Install now / Later; Later is remembered, no nagging; `-y`/`--json-events`/pipes are not consent). An existing working spotdl (pip/pipx/system, probed by actually importing it) is reused — newest wins, ties prefer yours, `TUNEGET_SPOTDL`/a picked path always wins. Otherwise pinned spotdl + its closure are downloaded from PyPI with pip, **every wheel verified against PyPI's SHA-256**, installed offline from those verified wheels into `<deps>/spotdl/current/site-packages`, pruned (no spotdl-web/Pillow/pymongo/redis/fastapi), import-tested, then swapped in atomically with the previous tree kept for rollback. It runs in its own subprocess under a real Python 3.11+ (yours, or — Windows .exe with no Python — the official python.org embeddable runtime, pinned + SHA-256, offered in the same consent). Without spotdl, Spotify preview still works and downloads show an install/repair state; YouTube/local features are unaffected | Automatic after Spotify consent: newest PyPI release, same verify/test/swap/rollback, in the background, never disturbing a running download |
| **rich** (~2 MB download) | **No** — external since 1.7.0 | Installed for the user with the general first-run consent, or on first terminal-dashboard use; an existing copy is reused. Without it the CLI is plain text | Automatic after consent |
| **pywebview** (+ bottle/proxy_tools, ~1.8 MB) | Yes — the one deliberate exception | Shipped with Tuneget: it **is** the desktop window that shows the consent dialog itself, and its GTK/WebKit backend must match the system | With Tuneget releases |

## First run / consent

Nothing is downloaded silently. If no runnable ffmpeg is found, the app
window shows a setup dialog (and the terminal asks before a download),
explaining the approximate size, the source, and the exact install folder,
with three choices:

- **Install now** — verified download into the user folder (below).
- **Use existing** — point Tuneget at an ffmpeg you already have
  (also: `TUNEGET_FFMPEG=/path/to/ffmpeg`, or `tg deps --ffmpeg-path …`).
- **Later** — remembered; Tuneget keeps working with a safe fallback:
  video downloads use a pre-merged format and audio keeps its original
  format instead of mp3/m4a/opus, with a clear warning and a fix button.
  Install any time from **Settings & health → Dependencies** or
  `tg deps install`.

A candidate ffmpeg only counts if `ffmpeg -version` actually runs — a
binary that exists but cannot load its libraries is treated as missing
(that exact failure caused "merging of multiple formats but ffmpeg is not
installed" in the Snap before).

Discovery: `TUNEGET_FFMPEG` and a user-picked path win outright (your
explicit choice). Otherwise the user-managed copy, `PATH` and well-known
locations (`/usr/bin`, Homebrew, WinGet links, Chocolatey, Scoop, …) are
all probed and the **newest runnable version wins** — ties prefer the
system copy you already have. ffprobe, when one already exists, is
paired from the same folder, then `PATH`, known locations, then the
managed copy. A missing ffprobe never prompts and never downloads.

**Snap note:** strict confinement cannot execute the *host's* ffmpeg, so
under Snap the managed copy is installed into the Snap's user data
folder (`$SNAP_USER_DATA/deps`) after consent. It is still not part of
the snap package — the snap itself stays small, and removing the snap
with its data removes the copy.

**macOS note:** there is no managed ffmpeg build for macOS in this round;
install it with `brew install ffmpeg` and Tuneget finds it automatically.

## Where managed copies live

- Snap: `$SNAP_USER_DATA/deps`
- Linux: `$XDG_DATA_HOME/tuneget/deps` (`~/.local/share/tuneget/deps`)
- Windows: `%LOCALAPPDATA%\Tuneget\deps`
- macOS: `~/Library/Application Support/Tuneget/deps`
- Overrides: `TUNEGET_DEPS_DIR`, or `TUNEGET_HOME/deps`

Layout: `ffmpeg/current/bin/ffmpeg` (plus `ffprobe` only if the user
added it) and `ffmpeg/previous` kept for rollback (ffmpeg only), `python/yt-dlp-<version>/`,
`spotdl/current/site-packages/` (+ `spotdl/previous`), `rich/current/`,
`python-runtime/` (Windows only, if needed), and `state.json` (consent,
versions, last update check, auto-update setting). Downloads are staged,
verified, run/import-tested, then swapped in atomically; if the new copy
fails its check, the previous copy is restored.

## Automatic updates

After the first consent, Tuneget checks for dependency updates at the
configured interval — **daily by default**, hourly to weekly or off
(Settings → Dependencies, or `tg deps --check-interval-hours 6`). **Checking, downloading and staging run in a background
thread — the app window, the terminal and running downloads are never
blocked or frozen.** If a video download is using the current ffmpeg,
the verified new copy waits staged (`ffmpeg/pending`) and the atomic
swap happens only once nothing is running (a watcher applies it then,
or the next start/update does); yt-dlp always activates on the next
start. Settings → Dependencies and `tg deps status` show a calm state
line (checking / downloading in the background % / ready, activates
when idle / updated / failed) with one light toast on completion — no
popups, no modals. A failed background update leaves the working copy
untouched (rollback) and is reported only there.

yt-dlp updates whenever a newer wheel appears **and** every existing
copy is older; the managed ffmpeg (~65 MB download, ~181 MB installed
on Linux x64, ffmpeg only) auto-updates at most monthly, because
FFmpeg-Builds publishes
a new autobuild every day and re-downloading it daily would be
wasteful. `tg deps update` always applies the newest build immediately.
A current system ffmpeg belongs to your package manager and is never
touched or duplicated; a genuinely old one is updated via a managed
copy alongside it, never by modifying the system copy.

Turn it off (or back on) in **Settings → Dependencies → Update
automatically**, or:

```bash
tg deps --no-auto-update
tg deps --auto-update
tg deps --check-interval-hours 6   # 1, 6, 12, 24 (default), 72, 168, 0=off
tg deps --notify                   # desktop notification (default)
tg deps --no-notify
tg deps --background               # check even when Tuneget is closed
tg deps --no-background
```

## Update notifications (1.7.5)

When an update is ready (or was installed automatically), Tuneget shows
an in-app banner and a sidebar badge, plus a desktop notification.
Clicking the notification opens **Settings → Dependencies** and starts
the update. Outside Snap, "check even when Tuneget is closed" registers
a systemd user timer (Linux), a LaunchAgent (macOS) or a Task Scheduler
task (Windows) that runs `tg deps check-notify` at the chosen interval.
Inside strict Snap no user-session background service can be registered
from the sandbox (snap daemons run as root in the system session, with
no desktop notification access), so checks run on launch and while the
window is open; Settings states this plainly.

## Commands

```bash
tg deps            # status: versions, sources, folder, last check
tg deps install    # consent + install only what is missing/old (existing current copies are reused)
tg deps install spotdl   # just spotdl (Spotify) / rich / yt-dlp / ffmpeg / ffprobe (optional) / all
tg deps update     # update managed copies now
tg deps check      # check for updates, download nothing
tg deps check-notify  # check + desktop notification (what the timer runs)
tg deps --ffmpeg-path /usr/bin/ffmpeg   # use an existing ffmpeg
tg doctor          # full health check, including dependencies
```

Scripts must pass consent explicitly: `tg deps install --yes`.
`-y` on a download command is **not** consent to download dependencies.

## Privacy / sources

Dependency downloads go only to GitHub (`yt-dlp/FFmpeg-Builds` releases and
its API), PyPI (`yt-dlp`, `spotdl`, `rich` and their closures, plus a
pinned pip wheel when the interpreter has no pip) and — Windows only,
when no Python exists — python.org (embeddable runtime), over HTTPS,
with SHA-256 verification of every file/wheel.
No telemetry is sent; the update check asks those two sources what the
newest version is, at the configured interval, and only after you consented to a
managed install. Declining (Later) means no dependency downloads at all.
