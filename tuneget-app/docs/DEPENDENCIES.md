# External dependencies — small package, user-installed tools

Tuneget is deliberately small. Heavy or fast-moving tools are **not bundled**
into the Snap, the `.deb`, or the Windows `.exe`. On first need Tuneget asks
the user, then installs a verified copy **for that user** (no admin/sudo)
and connects to it. After that first consent, managed copies are kept up to
date automatically.

## What lives where, and why

| Dependency | In the package? | How it is obtained | Updates |
|---|---|---|---|
| **ffmpeg + ffprobe** (~65 MB download on Linux, ~206 MB on Windows) | **No** — removed from the Snap in 1.6.0, only `Recommends:` in the `.deb`, never in the `.exe` | Existing system/custom ffmpeg if runnable; otherwise, after the user agrees, a pinned build from [yt-dlp/FFmpeg-Builds](https://github.com/yt-dlp/FFmpeg-Builds) (the builds yt-dlp recommends), SHA-256 verified | Automatic after consent: latest FFmpeg-Builds release, verified against the SHA-256 digest GitHub publishes for the asset |
| **yt-dlp** (3.2 MB wheel, changes often) | Small pure-Python **baseline only**, so the very first run works before consent/offline | Newest wheel from [PyPI](https://pypi.org/project/yt-dlp/), SHA-256 verified, import-tested, installed for the user and put first on `sys.path` on the next start | Automatic after consent; a broken external copy falls back to the bundled baseline |
| **spotdl** | Yes — bundled library | Shipped with Tuneget | With Tuneget releases. spotdl is a library API with a large native dependency tree (curl_cffi, rapidfuzz, pydantic-core, …); moving it into a user-managed venv would risk breaking Spotify, and the package already prunes its heavy optional parts (Pillow, pymongo, redis, spotdl-web). This is the one deliberate exception. |
| **rich** and other small Python libraries | Yes | Shipped with Tuneget | With Tuneget releases; removing them would break first run for a negligible saving |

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

Discovery order: `TUNEGET_FFMPEG` → user-picked path → user-managed copy →
`PATH` → well-known locations (`/usr/bin`, Homebrew, WinGet links,
Chocolatey, Scoop, …).

**Snap note:** strict confinement cannot reliably execute the *host's*
ffmpeg, so under Snap the managed copy is installed into the Snap's user
data folder (`$SNAP_USER_DATA/deps`) after consent. It is still not part
of the snap package — the snap itself stays small, and removing the snap
with its data removes the copy.

**macOS note:** there is no managed ffmpeg build for macOS in this round;
install it with `brew install ffmpeg` and Tuneget finds it automatically.

## Where managed copies live

- Snap: `$SNAP_USER_DATA/deps`
- Linux: `$XDG_DATA_HOME/tuneget/deps` (`~/.local/share/tuneget/deps`)
- Windows: `%LOCALAPPDATA%\Tuneget\deps`
- macOS: `~/Library/Application Support/Tuneget/deps`
- Overrides: `TUNEGET_DEPS_DIR`, or `TUNEGET_HOME/deps`

Layout: `ffmpeg/current/bin/{ffmpeg,ffprobe}` (+ `ffmpeg/previous` kept
for rollback), `python/yt-dlp-<version>/`, and `state.json` (consent,
versions, last update check, auto-update setting). Downloads are staged,
verified, run/import-tested, then swapped in atomically; if the new copy
fails its check, the previous copy is restored.

## Automatic updates

After the first consent, Tuneget checks for dependency updates at most
once a day, in the background, and **never while a download is running**.
yt-dlp updates whenever a newer wheel appears; the managed ffmpeg
(~65 MB download, ~345 MB installed on Linux) auto-updates at most
monthly, because FFmpeg-Builds publishes a new autobuild every day and
re-downloading it daily would be wasteful. `tg deps update` always
applies the newest build immediately.
Only managed copies are updated — a system ffmpeg belongs to your package
manager and is never touched. yt-dlp updates take effect on the next
Tuneget start.

Turn it off (or back on) in **Settings & health → Dependencies →
Update automatically**, or:

```bash
tg deps --no-auto-update
tg deps --auto-update
```

## Commands

```bash
tg deps            # status: versions, sources, folder, last check
tg deps install    # consent + install ffmpeg (if missing) and newest yt-dlp
tg deps update     # update managed copies now
tg deps check      # check for updates, download nothing
tg deps --ffmpeg-path /usr/bin/ffmpeg   # use an existing ffmpeg
tg doctor          # full health check, including dependencies
```

Scripts must pass consent explicitly: `tg deps install --yes`.
`-y` on a download command is **not** consent to download dependencies.

## Privacy / sources

Dependency downloads go only to GitHub (`yt-dlp/FFmpeg-Builds` releases and
its API) and PyPI (`yt-dlp`), over HTTPS, with SHA-256 verification.
No telemetry is sent; the update check asks those two sources what the
newest version is, at most once a day, and only after you consented to a
managed install. Declining (Later) means no dependency downloads at all.
