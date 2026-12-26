# Progress Tracker

_Last updated: 2026-12-26_

## Completed milestones

| Milestone | Date | Notes |
|---|---|---|
| Kickoff: repo inspection, architecture, roadmap | 2026-12-20 | Folder was empty; Python 3.12.7, Git, Docker present |
| 0.0 Workspace setup | 2026-12-20 | git repo (`main`), `.gitignore`, `.venv`, pinned deps, pytest config with markers, `.env.example`, docs. Commit `d6f2fa5` |
| 0.1 First LLM API call | 2026-12-20 | `phase0/config.py`, `phase0/llm_call.py` (Interactions API, streaming and non-streaming, timeout and retries). Notes: [docs/learning/0.1-llm-apis.md](learning/0.1-llm-apis.md) |
| 0.2 Embeddings and cosine similarity | 2026-12-21 | `phase0/similarity.py` (cosine by hand and with NumPy, matrix, Jaccard), `phase0/embeddings.py` (task prefixes, hash cache, count check), experiment results. Notes: [docs/learning/0.2-embeddings.md](learning/0.2-embeddings.md) |
| Docs: code-flow standard (applied to 0.0–0.2) | 2026-12-25 | [docs/learning/CODE_FLOW.md](learning/CODE_FLOW.md) single reference. "Code flow" sections added to the 0.1 and 0.2 notes. `CLAUDE.md` working agreement. |
| 0.3 RAG pipeline built by hand | 2026-12-25 | `phase0/documents.py`, `chunking.py`, `retrieval.py`, `rag.py`, `chunking_experiment.py`; 5 fictional documents. Notes: [docs/learning/0.3-manual-rag.md](learning/0.3-manual-rag.md) |
| 0.4 Limitations of RAG (**completes Phase 0**) | 2026-12-26 | `phase0/limitations.py`: 8 scenarios and `diagnose()`. Phase 0 recap in the notes: [docs/learning/0.4-rag-limitations.md](learning/0.4-rag-limitations.md). Added GLOSSARY.md and DECISIONS.md. |
| 1.1 FastAPI foundation | 2026-12-26 | `app/`: app factory, `Settings`, JSON logging, request-context middleware, `GET /health`. Notes: [docs/learning/1.1-fastapi-foundation.md](learning/1.1-fastapi-foundation.md) |

Remote: https://github.com/Alok1725/Whtsp-Support-Agent. Each milestone is committed when it is completed. **Pushing is on hold from 1.1** until repository visibility is decided.

## Current milestone

**Phase 1, Milestone 1.2: PostgreSQL + pgvector foundation.** 1.1 is complete. Waiting for approval to start 1.2.

## Pending

- Phase 1: PostgreSQL + pgvector, WhatsApp webhook, connect RAG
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
| 2026-12-20 | `python -m pytest tests/unit/phase0` (before implementation) | Collection error `ModuleNotFoundError` (expected TDD red step) |
| 2026-12-20 | `python -m pytest -q` | 23 passed, 2 deselected (live) |
| 2026-12-20 | `python -m pytest -m live -v` | 2 passed (real Gemini calls) |
| 2026-12-21 | `python -m pytest -q` (new 0.2 tests, before implementation) | 3 collection errors (expected TDD red step) |
| 2026-12-21 | `python -m pytest -q` | 64 passed, 3 deselected |
| 2026-12-21 | `pytest tests/live/test_gemini_embeddings_live.py -m live` | 1 passed (real embeddings: separate, 768-d, normalized) |
| 2026-12-25 | `python -m pytest -q` (0.3 tests, before implementation) | 5 collection errors (expected TDD red step) |
| 2026-12-25 | `python -m pytest -q` | 110 passed, 4 deselected |
| 2026-12-25 | `pytest tests/live/test_rag_live.py -m live` | 1 passed (real embeddings and chat) |
| 2026-12-26 | `python -m pytest -q` (0.4 tests, before implementation) | 1 collection error (expected TDD red step) |
| 2026-12-26 | `python -m pytest -q` (first implementation) | 1 failed, 127 passed: the "500" pattern also matched "$3,500"; fixed |
| 2026-12-26 | `python -m pytest -q` | 128 passed, 4 deselected |
| 2026-12-26 | `python -m phase0.limitations`, run twice | All 8 diagnoses as expected, both times |
| 2026-12-26 | `pytest -q tests/api tests/unit/core` (1.1, before implementation) | `ModuleNotFoundError: app` (expected TDD red step) |
| 2026-12-26 | `python -m pytest -q` | 154 passed, 4 deselected |
| 2026-12-26 | Real server (`uvicorn --factory --reload`), manual requests | `/health` 200, `/docs` 200, unknown path 404; fake query token absent from output |

## Known issues

- ngrok not installed yet (needed in Phase 1.3).
- Gemini free-tier quota is tight. Mitigations are recorded in the PROJECT_BRIEF addendum.
- Free-tier limits (AI Studio, 2026-12-21): Flash-Lite 15 RPM / 250K TPM / **500 RPD**; Embedding 2: 100 RPM / 30K TPM / 1K RPD. Phase 4 must budget chat calls (see docs/learning/0.1 §8).
- The default system instruction causes needless "I do not have details…" disclaimers. To revisit when prompts are designed for RAG (0.3).
- Embeddings rate CS-301 vs CS-302 at 0.985 cosine (near-duplicate). Hypothesis: keyword search fixes this. To be measured in Phase 3.
- ~~Does a multi-text embedding call count as 1 request or N?~~ **Resolved 2026-12-25: per text** (the dashboard showed 10 after 8 + 2 texts). 1,000 RPD = 1,000 texts a day.
- Fixed-size chunks can lose their heading: `course_catalogue#1` states a prerequisite without naming the course, and the model cited it. Studied in 0.4. Consider splitting at headings in 1.4.
- Questions whose evidence is spread over documents are abstained on or answered incompletely (evidence ranked 5th and 12th with K = 3). To be re-measured with hybrid search in Phase 3.
- Out-of-scope questions still score high (0.643, against 0.720 for a correct chunk), so a similarity threshold is unreliable for abstention.
- Chat and embedding failures raise unrelated exception types. `except errors.APIError` misses chat errors. Unify in the provider adapter (1.4).
- `llm_call.main` doesn't catch `ValueError` (blank question) or SDK API errors, so they show as a traceback. To fix with input validation and the provider adapter in 1.4.
- `embeddings_demo` imports `create_client` from `llm_call` (coupling). Move it to a provider module in 1.4.

## Important decisions

| Decision | Reason |
|---|---|
| Python 3.12.7 (not 3.11) | Already installed and supported by our planned stack |
| Built-in `venv` + pinned `requirements*.txt` | Nothing extra to install, fully visible mechanics; `uv` is a possible later upgrade |
| PostgreSQL runs in Docker | No local install needed; same setup in dev and deployment |
| Gemini for generation and embeddings | One key, free tier, provides embeddings (Groq lacks an embeddings endpoint, to be re-verified) |
| Live-API and eval tests skipped by default | Protect quota; keep routine test runs fast and free |
| Project stays in the OneDrive folder | User confirmed sync is disabled for it |
| Gemini Interactions API, `gemini-3.5-flash-lite` | Currently documented API; stable low-cost model (verified 2026-12-20) |
| No temperature parameter | Gemini 3.5+ ignores it silently; we don't rely on determinism |
| `thinking_level="low"`, `store=False` | Keep hidden billed tokens low; don't retain conversations at the provider |
| `.gitattributes` with LF line endings | Prevents CRLF breaking shell scripts in Linux containers |
| `gemini-embedding-2` at 768 dimensions | About 0.2 MTEB points below 1536; a quarter of 3072's storage; within pgvector's index dimension limit |
| Chunks of 80 words with 20 overlap, K = 3 | 8/8 hit@3 on a small labelled set, with half the text of 200/40. To be re-tested in Phase 4. |
| Embedding cache keyed by hash(model, dims, text) | 1K requests/day quota; keeps incompatible vector spaces from mixing |
| App factory, `pydantic-settings`, standard-library JSON logging, Uvicorn access log off | See ADR-005 in DECISIONS.md |
