"""Build single-file exe: python build_exe.py (target OS).

NOTHING heavy is bundled (1.7.0): no ffmpeg/ffprobe, no yt-dlp, no
spotdl, no rich. On first use Tuneget asks the user, then installs
verified copies into %LOCALAPPDATA%\\Tuneget\\deps (or reuses existing
system copies) and keeps them up to date automatically. If the user has
no Python at all, the official python.org embeddable runtime is offered
(pinned + SHA-256) so spotdl/rich can run. See tuneget/deps.py."""
import PyInstaller.__main__ as P, os
sep = ";" if os.name == "nt" else ":"
icon = ["--icon", "assets/tuneget.ico"] if os.path.exists("assets/tuneget.ico") else []
excl = []
for m in ["PIL", "pymongo", "bson", "gridfs", "redis", "fastapi", "starlette",
          "uvicorn", "datastar_py", "jinja2", "spotdl", "yt_dlp", "rich",
          "curl_cffi", "rapidfuzz", "pydantic", "pykakasi", "tkinter",
          "test"]:
    excl += ["--exclude-module", m]
P.run(["tuneget_app.py", "--name", "tuneget", "--onefile", "--clean", "--noupx"] + (["--strip"] if os.name != "nt" else []) + icon + excl +
      ["--add-data", f"tuneget/web{sep}tuneget/web",
       "--add-data", f"tuneget/spotdl_worker.py{sep}tuneget"])
