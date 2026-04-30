# Project Guidelines for AI Agents

## Reference Documentation

- Before exploring or modifying the codebase, read [REFERENCE.md](REFERENCE.md) first (starting with its diagrams). It documents the architecture, HTTP/file contracts, external `llama-server` setup, invariants, pitfalls, and extension recipes.
- After making architectural, API, schema, or contract changes, update [REFERENCE.md](REFERENCE.md) to reflect the new end state.
- When updating [REFERENCE.md](REFERENCE.md) or its PlantUML diagrams, load and follow the `document-software` skill, and re-render the SVGs into `diagrams/` (never `docs/`, which `vite build` wipes via `emptyOutDir: true`).

## Build & Verification

- Frontend production build: `cd frontend && npm run build` (`vue-tsc --noEmit && vite build` -> writes single-file `docs/index.html`).
- Backend syntax check: compile all files in `api/` and `api/routers/` via `python -m py_compile`.
