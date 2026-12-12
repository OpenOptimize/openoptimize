# 2. One repository, four parts

Status: accepted, 2026-12-12

## Context

The product is a Django backend, a Python brief builder, a TypeScript scorer
and a React frontend. They change together and are released together.

## Decision

One repository:

| Path | What it is |
|---|---|
| `backend/` | Django project: API, data model, background jobs |
| `backend/engine/` | Brief builder. Plain Python with no Django imports, so it can be run and tested on its own |
| `packages/scorer/` | The score. TypeScript, no runtime dependencies |
| `frontend/` | React app (Vite, Tailwind, Tiptap) and the design system |
| `docs/` | Methodology, decision records, guides |
| `ee/` | Reserved for commercially licensed code |

Python is managed with uv, JavaScript with npm workspaces (npm ships with Node, so there is nothing extra to install). Docker Compose at
the root runs everything.

## Consequences

One pull request can change the brief format, the scorer and the screen that
shows it. The cost is a CI run that covers two languages.
