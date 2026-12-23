# VidFlow

**Status**: Integrated
**Created**: 2026-09-21
**Mode**: Phase 1 skeleton

## 1. Project Overview

VidFlow is a Linux desktop video downloader built with Electron 32, React 18, TypeScript, and Vite. A Python 3.11 FastAPI sidecar owns downloader orchestration and process-boundary concerns.

## 2. Goals & Scope

Phase 1 must provide:

- A Linux-capable Electron 32 desktop shell with a secure preload bridge.
- A React 18 + TypeScript + Vite renderer with a polished VidFlow workspace layout.
- A Python 3.11 FastAPI sidecar with health/status endpoints and a typed API boundary.
- A launch configuration that starts the sidecar and connects Electron to it during development.
- Stable domain models for download jobs, progress, history, settings, and errors.
- A premium UI foundation using intentional layout, responsive states, and inline SVG icon components.
- Clear extension points for later provider adapters, queue management, persistence, downloads, and packaging.

Phase 1 does not include production provider integrations, authentication, cloud services, media transcoding, or a completed download engine.

## 3. Architecture

The application is a local desktop system with three processes:

- **Electron main process**: owns the application lifecycle, windows, sidecar startup/shutdown, IPC registration, and OS integration.
- **React renderer**: owns navigation, job entry, queue/history presentation, empty/loading/error states, and visual interaction.
- **FastAPI sidecar**: owns the future downloader service boundary, health checks, validation, job orchestration, and progress events.

Communication is local-only. Renderer code reaches privileged capabilities through a narrow typed preload API; it must not access Node.js or arbitrary IPC channels. The sidecar is bound to loopback, uses a generated per-session token when needed, and exposes versioned REST/WebSocket seams for future job control and progress streaming.

## 4. Services

### Desktop frontend

- **Service ID**: `frontend`
- **Runtime**: Electron 32 with Chromium renderer
- **Language**: TypeScript
- **Framework**: React 18 + Vite
- **Responsibilities**: shell layout, route/view state, download composer, queue/history surfaces, design system primitives, typed sidecar client, and user-facing error states.

### Python sidecar

- **Service ID**: `backend`
- **Runtime**: Python 3.11
- **Framework**: FastAPI with Uvicorn
- **Responsibilities**: health endpoint, API versioning, request validation, job model boundary, future provider adapters, progress/event contract, and graceful shutdown.

### Phase 1 process contract

- `GET /api/v1/health` returns sidecar readiness and version metadata.
- `GET /api/v1/capabilities` returns feature flags so the UI can distinguish skeleton capabilities from implemented providers.
- A typed client and typed FastAPI schemas are created for future job endpoints without pretending that downloading is complete.
- Sidecar startup failures surface in the desktop UI with retry and diagnostics affordances.

## 5. Data Stores

**Data Stores**: No datastore required for Phase 1

Phase 1 uses in-memory state only. The architecture reserves a repository boundary for a later SQLite-backed local history/settings store and a filesystem download service. No remote database, cloud storage, or authentication is required for the desktop application.

## 6. Design System & UI

**Component Library**: Tailwind CSS + shadcn/ui
**Visual Direction**: Premium media utility with a dark graphite canvas, warm electric-lime accent, crisp neutral typography, restrained borders, and high-signal status colors.
**Typography**: Use a distinctive bundled or system-available sans family with clear numeric treatment for progress and metadata. Avoid default browser styling and oversized marketing typography.
**Iconography**: Use consistent inline SVG icon components with accessible labels/tooltips. Icons must represent familiar actions such as add, paste, download, pause, cancel, open folder, settings, history, and status; do not use emoji or ad hoc text glyphs.
**Core Views**: Sidebar navigation, dashboard/download composer, active queue, history, and settings placeholders with complete loading, empty, error, and disabled states.
**Interaction**: Keyboard-accessible controls, visible focus states, compact command-oriented controls, stable dimensions for progress rows and toolbar actions, and responsive behavior for narrow windows.
**Motion**: Subtle page-load and queue-state transitions only; respect reduced-motion preferences.

## 7. Phase 1 Implementation

Create the initial project skeleton with a clear top-level separation for `desktop`, `renderer`, `shared`, and `sidecar` concerns. Include:

- Electron main entry, preload bridge, secure `BrowserWindow` defaults, and development/production URL handling.
- Vite renderer entry, React root, route/view model, Tailwind/shadcn theme tokens, and reusable SVG icon set.
- Typed shared contracts for health, capabilities, jobs, progress, settings, and error responses.
- FastAPI application factory, CORS limited to the local renderer origin, `/api/v1/health`, `/api/v1/capabilities`, structured errors, and graceful shutdown.
- Development scripts that install/run the TypeScript app and Python sidecar predictably on Linux.
- Unit/API smoke tests for the sidecar health contract and renderer-side API client parsing.
- Repository documentation covering prerequisites, local startup, architecture, and the Phase 1 boundary.

## 8. Future Phases

Phase 2 adds provider discovery and download execution behind an adapter interface, with queue controls, progress streaming, cancellation, retry, and destination selection. Phase 3 adds SQLite persistence for history/settings, richer media metadata, concurrent job policies, and resilient sidecar supervision. Phase 4 adds Linux packaging and release artifacts, including AppImage/deb evaluation, bundled Python sidecar strategy, signing/reproducibility checks, and production diagnostics.

## 9. Validation & Acceptance

Phase 1 is complete when:

- The desktop app launches on Linux and renders the VidFlow shell without browser console errors.
- Electron communicates with the sidecar only through the preload bridge and the sidecar health check is visible in the UI.
- The sidecar starts and stops cleanly, binds only to loopback, and passes its API smoke tests.
- TypeScript, Python, and frontend checks pass using documented commands.
- The UI has intentional empty/loading/error states, keyboard focus behavior, responsive layout, and accessible SVG controls.
- No download provider is represented as functional until its backend capability is implemented.
