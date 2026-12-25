#!/usr/bin/env python3
"""Prune the bundled vendor tree and GUARD the 1.7.0 rule: nothing heavy
is bundled. Only pywebview (+ bottle/proxy_tools) may ship; ffmpeg,
yt-dlp, spotdl and rich are installed for the user on first use (see
tuneget/deps.py). If a build ever pulls them in again, fail loudly
instead of silently shipping a fat package.
Usage: prune_vendor.py <vendor-dir>"""
import os, shutil, subprocess, sys
root = sys.argv[1]
FORBIDDEN = ["spotdl", "yt_dlp", "yt_dlp_ejs", "rich", "pygments",
             "curl_cffi", "rapidfuzz", "pydantic", "pydantic_core",
             "pykakasi", "Cryptodome", "PIL", "pillow.libs", "ffmpeg",
             "ffprobe"]
bad = [n for n in FORBIDDEN if os.path.exists(os.path.join(root, n))]
if bad:
    sys.exit("prune_vendor: forbidden bundled libraries present: %s "
             "(they must stay external, see tuneget/deps.py)"
             % ", ".join(bad))
shutil.rmtree(os.path.join(root, "bin"), ignore_errors=True)
for dirpath, dirs, files in os.walk(root):
    if "__pycache__" in dirs:
        shutil.rmtree(os.path.join(dirpath, "__pycache__"),
                      ignore_errors=True)
        dirs.remove("__pycache__")
    for f in files:
        if f.endswith((".so", ".pyc")):
            p = os.path.join(dirpath, f)
            if f.endswith(".pyc"):
                os.remove(p)
            else:
                subprocess.run(["strip", "--strip-unneeded", p],
                               stdout=subprocess.DEVNULL,
                               stderr=subprocess.DEVNULL)
print("pruned", root)
