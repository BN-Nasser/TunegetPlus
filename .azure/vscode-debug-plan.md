# Azure Debug Plan

> This plan is the source of truth for generating the
> VS Code debug setup in this workspace.
>
**Status:** Implemented
> **Execution Mode:** Guided
> **Created:** 2026-09-21T00:00:00Z
**Last Updated:** 2026-09-21T00:20:00Z
>
> <!-- Guided Mode (default) - hand-holds the user through review and approval before generating. -->

---

## Prerequisites

| Tool / Extension | Category | Service(s) | Installed | Version |
|------------------|----------|------------|-----------|---------|
| Node.js | Runtime | `frontend` | ✅ | 22.22.1 |
| npm | Package manager | `frontend` | ✅ | 10.9.4 |
| Python | Runtime | `backend` | ✅ | 3.10.12 (project documents 3.11) |
| pip | Package manager | `backend` | ✅ | 22.0.2 |
| Chrome | Browser | `frontend` | ✅ | Detected at `/usr/bin/google-chrome` |

> ⚠️ **Action required:** The project documentation targets Python 3.11, but the visible interpreter is Python 3.10.12. Confirm the intended interpreter or create/use a Python 3.11 environment before approving the plan.

## Debug Configurations

Each checked row below produces a VS Code debug configuration in `.vscode/launch.json`.

| Generate | Debug Config Name | Service Label | Service Root | Project Type | Runtime | Version | Azure Dependencies |
|----------|--------------------|---------------|--------------|--------------|---------|---------|---------------------|
| [x] | VidFlow Desktop (debug) | Desktop frontend | `./apps/desktop` | frontend-spa | node-ts | 22.x | — |
| [x] | VidFlow Sidecar (FastAPI :8765) | Python sidecar | `./apps/core` | app-service | python | 3.11 | — |
| [x] | Debug All Services | Debug All Services | — | *Compound Config* | — | — | — |

<details>
<summary>ℹ️ Project Type Descriptions</summary>

| Project Type | Description |
|-------------|-------------|
| frontend-spa | Vite-powered React renderer hosted by the Electron desktop shell |
| app-service | FastAPI HTTP service served locally by Uvicorn |

</details>

> ℹ️ **Startup dependency:** The desktop frontend depends on the loopback FastAPI sidecar at runtime. The compound configuration should start the sidecar before launching the desktop client. Vite has no configured HTTP proxy; the Electron preload bridge owns the API connection.

## Orchestrator

No Azure service dependencies were detected, so no emulator containers are required for local debugging.

| Orchestrator | Container Runtime | Compose Command | Description |
|-------------|-------------------|-----------------|-------------|
| Not applicable | — | — | No local Azure emulators are needed for the current in-memory Phase 1 architecture |

## Emulators

No Azure dependency emulators are required.

## Architecture Diagram

During debugging, the compound configuration starts the FastAPI sidecar on loopback and then launches the Electron desktop client, whose typed preload bridge calls the sidecar's versioned REST API.

```mermaid
graph LR
    DESKTOP["VidFlow Desktop<br/>Electron + Vite"] -->|"typed preload bridge"| API["FastAPI Sidecar<br/>127.0.0.1:8765"]
```

## API Test Collections

When selected, the generation phase produces lightweight, runnable API smoke tests for the sidecar.

| Generate | Service | Description |
|----------|---------|-------------|
| [x] | Python sidecar | <details><summary>HTTP Endpoints (10)</summary><br>GET /api/v1/health<br>GET /api/v1/capabilities<br>POST /api/v1/phase7/chapter-ranges<br>POST /api/v1/phase7/import-list<br>GET /api/v1/phase7/subscriptions<br>POST /api/v1/phase7/subscriptions<br>POST /api/v1/phase7/subscriptions/:subscription_id/pause<br>POST /api/v1/phase7/subscriptions/:subscription_id/check<br>POST /api/v1/phase7/scheduled<br>POST /api/v1/phase7/promote-due<br><br></details> |

## Convenience Scripts

| Generate | Script | Registered In | Description |
|----------|--------|---------------|-------------|
| [x] | sidecar:dev | `./package.json` | Start the FastAPI sidecar on `127.0.0.1:8765` for local development |
| [x] | sidecar:test | `./package.json` | Run the sidecar pytest suite |

## Debug Configuration Checklist

Debug Configuration Checklist:
✅ VidFlow Desktop (debug) — Vite emitted `Local:`; `http://127.0.0.1:5173/` returned HTTP 200; desktop typecheck and build passed.
✅ VidFlow Sidecar (FastAPI :8765) — Uvicorn emitted `Uvicorn running on`; debug listener `127.0.0.1:5678` and `http://127.0.0.1:8765/api/v1/health` returned HTTP 200.
✅ VidFlow: Debug All Services — sequenced sidecar then desktop startup; each service started once, both reached ready signals, and both HTTP checks returned 200.
