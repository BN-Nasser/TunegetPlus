# VidFlow

VidFlow is a Linux desktop media workspace. Phase 1 and the optional Phase 7A foundation provide the Electron shell, a secure React renderer, and a loopback-only FastAPI sidecar with health diagnostics and automation contracts. Provider adapters, downloads, queue execution, persistence, and packaging are intentionally deferred.

## Prerequisites

- Node.js 20+ and npm 10+
- Python 3.11 with `python3.11` on PATH
- Optional media tools: `ffmpeg` and `yt-dlp` (the UI reports whether each is present)

## Local development

```bash
npm install
python3.11 -m venv .venv
.venv/bin/pip install -r apps/core/requirements.txt
npm run dev
```

The desktop command starts Vite, compiles Electron's main/preload process, and launches Electron. The sidecar is started by Electron on a random free `127.0.0.1` port with a per-session token. For an API-only run:

```bash
PYTHONPATH=apps/core .venv/bin/uvicorn app.main:app --host 127.0.0.1 --port 8765
```

## Checks

```bash
npm run typecheck
npm run build
PYTHONPATH=apps/core .venv/bin/pytest apps/core/tests -q
```

## Architecture

- `apps/desktop/src/main`: Electron lifecycle and sidecar supervision.
- `apps/desktop/src/preload`: narrow, typed `contextBridge` API.
- `apps/desktop/src/renderer`: React workspace UI and design tokens.
- `apps/desktop/src/shared`: contracts shared by preload and renderer.
- `apps/core/app`: FastAPI factory and versioned sidecar endpoints.

The sidecar exposes `GET /api/v1/health`, `GET /api/v1/capabilities`, and optional Phase 7A endpoints for chapter ranges, import-list parsing, subscriptions, and scheduled jobs. No datastore or seed data is used yet.