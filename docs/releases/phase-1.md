# Phase 1 — Platform Foundation and Administration Shell

## Included
- Python 3.11+ package using FastAPI, Pydantic Settings and Uvicorn.
- Application factory for deterministic tests and environment-aware OpenAPI docs.
- Liveness and basic readiness endpoints, including a versioned API route.
- Explicit CORS allow-list configuration.
- React/TypeScript/Vite Platform Owner administration navigation shell.
- Python tests, frontend build configuration, and GitHub Actions CI.

## Deliberate limitations
- Authentication/RBAC are not implemented yet; the console is a visual shell, not a secured admin interface.
- No user, role, tool, integration, approval, task or audit data is fabricated.
- Readiness does not check PostgreSQL or workers; dependency checks arrive with their owning phases.
- The frontend has no production administrative actions yet.

## Local verification
Backend: `python -m pip install -e ".[dev]" && pytest`, then `uvicorn harness.main:app --reload --app-dir src`.
Frontend: `cd frontend && npm install && npm run build && npm run dev`.

## Exit gate
CI must pass Python lint/tests and the frontend TypeScript production build. Record actual results before declaring this phase complete.
