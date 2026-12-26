# Tuneget engine contract (for Rukn and other apps)

Rukn reuses Tuneget's **features**, not the whole app. This is the stable surface.
All commands are non-interactive with the flags below; stdout is JSON only.

## Preview (thumbnails included)
```
tuneget preview --json URL [URL...]
→ {"items":[{"url","kind":"video|playlist|spotify","title","count","duration",
              "thumbnail","uploader","chapters":[{"title","start","end"}],
              "items":[{"index","id","url","title","duration","channel","thumb"}],
              "error"?}]}
```
Spotify items also carry `spotify_kind` and `folder_name` (the automatic
per-playlist folder name). Every playlist item carries `thumb` (real thumbnail URL) and its own `url`,
so a caller can render a YouTube-style list and download a selected subset by
passing those item URLs to `get`.

## Formats / subtitles / chapters
```
tuneget info --json URL
→ {"kind","id","url","title","duration","uploader","thumbnail",
   "formats":[{"id","height","fps","vcodec","acodec","size","label"}],
   "chapters":[...],"subtitles":["en","ar",...],"entries":[...]}
```

## Download with progress events
```
tuneget get URL [URL...] -y --json-events \
  [-q best|2160|1440|1080|720|480|360|240]        # video quality
  [-a -f mp3|m4a|opus|best -b 128|192|256|320]    # audio only
  [-o FOLDER]                                      # chosen output folder
  [--format-id ID] [--subs en,ar] [--split-chapters]
  [--sponsorblock remove|mark] [--template '%(uploader)s - %(title)s']
  [--trim 01:30-04:00] [--limit KBPS] [--fragments N] [--proxy URL]
  [--cookies FILE | --cookies-from-browser chrome] [--again]
→ one JSON object per line:
  {"event":"queued","added":[ids],"errors":[...],"skipped":[urls]}
  {"event":"job","id","title","group","state","pct","speed","eta","elapsed",
   "size","file","error","mode","quality","afmt","outdir"}
  {"event":"finished","jobs":[ ...same job objects... ]}
```
Exit code 0 = everything downloaded, 2 = some failed, 1 = nothing queued.
If a download with cookies configured fails, the engine retries it exactly
once without cookies (cookies can force a client some videos reject); the
event contract above is unchanged.
Already-downloaded items are skipped unless `--again`; unfinished queue items
persist across restarts (`~/.tuneget/tuneget.db`, override with `TUNEGET_HOME`).

## Python API (same engine, in-process)
```python
from tuneget import core
core.preview(urls)            # as above
core.analyze(url)             # as above
mgr = core.Manager(workers=3)
mgr.add(urls, mode="video", quality="720", afmt="mp3", bitrate="192",
        outdir="/chosen/folder", sponsorblock="remove", subs=["en"])
mgr.snapshot()                # job dicts, same shape as "job" events
mgr.pause(id); mgr.resume(id); mgr.cancel(id); mgr.retry(id)
# Spotify organization: outdir is the base folder; each playlist gets
# its own subfolder (named after it, or the edited folder name --
# sanitized, traversal-proof, de-duplicated with " (2)" in a batch):
mgr.add([], mode="audio", afmt="mp3", bitrate="192",
        outdir=core.get_spotify_base_dir(),          # persisted base
        spotify_items=[{"url": playlist_url, "folder": "My name"}, ...])
core.set_spotify_base_dir("/chosen/base")            # saved, survives restarts
mgr.rename_group_folder("New name", group="Spotify: Old name",
                        outdir="/base/Old name")     # any time, even while
# downloading: applied between tracks, queued tracks land in the new folder
# HTTP equivalents: POST /api/add {spotify_items:[{url,folder}], outdir},
# POST /api/spotify/base-folder {path},
# POST /api/spotify/rename-folder {group, outdir, folder_name}
core.search_youtube(query)    # [{index,id,url,title,duration,channel,thumb}]
core.diagnostics()            # {yt_dlp, yt_dlp_source, ffmpeg, ffmpeg_path/version/source, node, spotdl, nvenc, vaapi, deps}
deps.status()                 # external deps: ffmpeg/yt-dlp state, consent, auto-update (tuneget/deps.py)
deps.install_all()            # ONLY after user consent: verified user-level ffmpeg + yt-dlp install
```
