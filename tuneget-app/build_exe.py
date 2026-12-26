"""Build single-file executables: python build_exe.py (target OS).

Two entry points are built from the exact same code and version:
``tuneget`` (the app / full command) and ``tg`` (the terminal command).
On Windows this produces ``tuneget.exe`` and ``tg.exe`` side by side, so
the terminal works from PowerShell/CMD exactly as it does on Linux --
keep both files in the same folder (and add that folder to PATH if you
want to type plain ``tg`` from anywhere).

NOTHING heavy is bundled (1.7.0): no ffmpeg/ffprobe, no yt-dlp, no
spotdl, no rich. On first use Tuneget asks the user, then installs
verified copies into %LOCALAPPDATA%\\Tuneget\\deps (or reuses existing
system copies) and keeps them up to date automatically. If the user has
no Python at all, the official python.org embeddable runtime is offered
(pinned + SHA-256) so spotdl/rich can run. See tuneget/deps.py."""
import os

# Both names, always: tuneget.exe + tg.exe on Windows, tuneget + tg on
# Linux. Same entry point, same features, same version.
EXECUTABLE_NAMES = ("tuneget", "tg")


def build_one(name):
    import PyInstaller.__main__ as P

    sep = ";" if os.name == "nt" else ":"
    icon = ["--icon", "assets/tuneget.ico"] if os.path.exists("assets/tuneget.ico") else []
    excl = []
    for m in ["PIL", "pymongo", "bson", "gridfs", "redis", "fastapi", "starlette",
              "uvicorn", "datastar_py", "jinja2", "spotdl", "yt_dlp", "rich",
              "curl_cffi", "rapidfuzz", "pydantic", "pykakasi", "tkinter",
              "test"]:
        excl += ["--exclude-module", m]
    P.run(["tuneget_app.py", "--name", name, "--onefile", "--clean", "--noupx"]
          + (["--strip"] if os.name != "nt" else []) + icon + excl
          + ["--add-data", f"tuneget/web{sep}tuneget/web",
             "--add-data", f"tuneget/spotdl_worker.py{sep}tuneget"])


def main():
    for name in EXECUTABLE_NAMES:
        build_one(name)


if __name__ == "__main__":
    main()
