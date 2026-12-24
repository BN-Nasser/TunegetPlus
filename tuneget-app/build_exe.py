"""Build single-file exe: python build_exe.py (target OS). Shrunk: no Pillow/pymongo/redis/spotdl-web.

ffmpeg/ffprobe are deliberately NOT bundled into the exe (small program):
on first use Tuneget asks the user, then installs a verified copy into
%LOCALAPPDATA%\\Tuneget\\deps (or uses a system ffmpeg) and keeps it and
yt-dlp up to date automatically. See tuneget/deps.py."""
import PyInstaller.__main__ as P, os
sep = ";" if os.name == "nt" else ":"
icon = ["--icon", "assets/tuneget.ico"] if os.path.exists("assets/tuneget.ico") else []
excl = []
for m in ["PIL", "pymongo", "bson", "gridfs", "redis", "fastapi", "starlette",
          "uvicorn", "datastar_py", "jinja2", "spotdl.web", "tkinter", "test"]:
    excl += ["--exclude-module", m]
P.run(["tuneget_app.py", "--name", "tuneget", "--onefile", "--clean", "--noupx"] + (["--strip"] if os.name != "nt" else []) + icon + excl +
      ["--add-data", f"tuneget/web{sep}tuneget/web",
       "--collect-submodules", "spotdl", "--collect-all", "yt_dlp",
       "--collect-all", "ytmusicapi", "--collect-all", "syncedlyrics",
       "--collect-all", "spotapi", "--collect-all", "spotipyfree",
       "--collect-all", "pykakasi", "--collect-all", "yt_dlp_ejs"])
