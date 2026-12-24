#!/usr/bin/env python3
"""Prune vendored deps: drop Pillow/pymongo/redis/spotdl-web, pycache, strip .so.
Usage: prune_vendor.py <vendor-dir>"""
import os, shutil, subprocess, sys
root = sys.argv[1]
DROP = ["PIL", "pillow.libs", "pymongo", "bson", "gridfs", "redis",
        "fastapi", "starlette", "uvicorn", "datastar_py", "multipart",
        "jinja2", "h11", "anyio", "opentelemetry", "bin"]
for name in DROP:
    p = os.path.join(root, name)
    shutil.rmtree(p, ignore_errors=True)
for name in os.listdir(root):
    if name.startswith(("pillow-", "pymongo-", "redis-", "fastapi-",
                        "starlette-", "uvicorn-", "datastar", "jinja2-",
                        "anyio-", "annotated_doc", "opentelemetry")):
        shutil.rmtree(os.path.join(root, name), ignore_errors=True)
# tiny stubs so spotipy/spotapi imports still succeed
for pkg, body in [("redis", "class RedisError(Exception): pass\n"
                   "class Redis:\n def __init__(s,*a,**k): raise RedisError('redis pruned')\n"),
                  ("pymongo", "class MongoClient:\n"
                   " def __init__(s,*a,**k): raise RuntimeError('pymongo pruned')\n")]:
    os.makedirs(os.path.join(root, pkg), exist_ok=True)
    open(os.path.join(root, pkg, "__init__.py"), "w").write(body)
# spotdl web UI is unused by TunegetPlus: stub it out
web = os.path.join(root, "spotdl", "web")
shutil.rmtree(web, ignore_errors=True); os.makedirs(web, exist_ok=True)
open(os.path.join(web, "__init__.py"), "w").close()
for rel, body in [("spotdl/console/web.py",
                   "def web(*a,**k): raise RuntimeError('spotdl web pruned')\n"),
                  ("spotdl/utils/web.py", "")]:
    p = os.path.join(root, rel)
    if os.path.isdir(os.path.dirname(p)):
        open(p, "w").write(body)
for dirpath, dirs, files in os.walk(root):
    if "__pycache__" in dirs:
        shutil.rmtree(os.path.join(dirpath, "__pycache__"), ignore_errors=True)
        dirs.remove("__pycache__")
    for f in files:
        if f.endswith((".so", ".pyc")):
            p = os.path.join(dirpath, f)
            if f.endswith(".pyc"):
                os.remove(p)
            else:
                subprocess.run(["strip", "--strip-unneeded", p],
                               stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
print("pruned", root)
