# Progress Tracker

_Last updated: 2026-12-20_

## Completed milestones

| Milestone | Date | Notes |
|---|---|---|
| Kickoff: repo inspection, architecture, roadmap | 2026-12-20 | Folder was empty; Python 3.12.7, Git, Docker present |
| 0.0 Workspace setup | 2026-12-20 | git repo (`main`), `.gitignore`, `.venv`, pinned deps, pytest config with markers, `.env.example`, docs |

## Current milestone

**0.1: First LLM API call (Gemini).** Waiting for approval to start.

## Pending

- Phase 0: 0.1 LLM call → 0.2 embeddings + cosine similarity → 0.3 manual RAG → 0.4 limitations
- Phase 1: FastAPI foundation, PostgreSQL + pgvector, WhatsApp webhook, connect RAG
- Phase 2: LangGraph workflow, escalation, memory
- Phase 3: Hybrid search (vector baseline → full-text → RRF)
- Phase 4: Evaluation framework
- Phase 5: Security and guardrails
- Phase 6: Optional enhancements (only if a measured need exists)
- Phase 7: Docker, deployment, documentation

## Test log

| Date | Command | Result |
|---|---|---|
| 2026-12-20 | `python -m pytest -v` | 6 passed, 0 failed |
| 2026-12-20 | `python -m pytest -m security -q` | 3 passed, 3 deselected |

## Known issues

- ngrok not installed yet (needed in Phase 1.3).
- Gemini free-tier quota is tight. Mitigations are recorded in the PROJECT_BRIEF addendum.

## Important decisions

| Decision | Reason |
|---|---|
| Python 3.12.7 (not 3.11) | Already installed and supported by our planned stack |
| Built-in `venv` + pinned `requirements*.txt` | Nothing extra to install, fully visible mechanics; `uv` is a possible later upgrade |
| PostgreSQL runs in Docker | No local install needed; same setup in dev and deployment |
| Gemini for generation and embeddings | One key, free tier, provides embeddings (Groq lacks an embeddings endpoint, to be re-verified) |
| Live-API and eval tests skipped by default | Protect quota; keep routine test runs fast and free |
| Project stays in the OneDrive folder | User confirmed sync is disabled for it |
