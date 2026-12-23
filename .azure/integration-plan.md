# VidFlow Integration Handoff

## Backend
- Folder: `apps/core`
- Run: `PYTHONPATH=apps/core .venv/bin/uvicorn app.main:app --host 127.0.0.1 --port 8765`
- Build/check: `PYTHONPATH=apps/core .venv/bin/pytest apps/core/tests -q`
- Health: `GET /api/v1/health`

## Frontend
- Folder: `apps/desktop`
- Build: `npm --workspace apps/desktop run build`
- Dev: `npm --workspace apps/desktop run dev`
- API seam: `src/preload/preload.ts` and `src/shared/contracts.ts`; renderer consumes `window.vidflow`.
- Mock files to delete: none currently. Do not add mock datasets, mock client, preview state switcher, or corner switcher.

## API routes
- `GET /api/v1/health`
- `GET /api/v1/capabilities`

## Database
- Type: none in Phase 1
- Migrations: none
- Connection env vars: none
- Explicitly create NO seed data.

## Shared types
- `apps/desktop/src/shared/contracts.ts`
- Renderer access: `window.vidflow` through the typed preload bridge.

## Services
- Essential: Electron desktop shell, React/Vite renderer, FastAPI/Uvicorn sidecar, ffmpeg/yt-dlp presence reporting.
- Enhancement: provider adapters, download execution, queue controls, persistence, history, packaging.

## Integration results

- Database migrations: N/A for Phase 1. The project plan specifies in-memory state only and no SQL/PostgreSQL datastore; no migration or seed files were created.
- Backend tests: `7 passed` with `PYTHONPATH=apps/core /home/mo/.local/bin/pytest apps/core/tests -q`.
- Backend smoke test: `GET /api/v1/health`, `GET /api/v1/capabilities`, and all registered Phase 7A routes returned `200` from Uvicorn on `127.0.0.1:8765`.
- Frontend wiring: removed the hard-coded preview health fallback from `apps/desktop/src/renderer/App.tsx`; status now comes only from the typed Electron preload bridge.
- Runtime fix: made Electron main-process paths ESM-compatible and used the available `python3` executable for sidecar startup.
- Frontend validation: `npm --workspace apps/desktop run typecheck` and `npm --workspace apps/desktop run build` passed.
- End-to-end validation: Vite served the renderer on `http://127.0.0.1:5173/` while the FastAPI sidecar ran concurrently, and Electron launched with a renderer process.