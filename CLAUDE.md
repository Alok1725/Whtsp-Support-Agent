# CLAUDE.md: working agreement for this repository

Read first: `docs/PROJECT_BRIEF.md` (full spec and addendum) and `docs/PROGRESS.md` (current milestone, test log, known issues).

## Process
- One milestone at a time. Explain concepts before implementing. Wait for approval before each new milestone or phase.
- TDD for deterministic code: write the failing test, watch it fail, implement, then run the full regression suite.
- Verify external APIs against the official docs **and** the installed SDK source. Never invent endpoints, fields or model names.
- Report only tests that were actually run. Never invent evaluation numbers.
- At the end of each milestone: update PROGRESS.md, the milestone notes and CODE_FLOW.md, then commit and push.

## Documentation standard (required every milestone)
Each `docs/learning/<milestone>.md` is printable, self-contained study notes containing:
1. Concepts (what, why, how it works, alternatives, trade-offs).
2. **Code flow:** the full execution trace from the entry point (caller → callee → return value → next call), including SDK internals that matter (HTTP endpoints) and database or provider calls.
3. The **data shape** at each step.
4. **Complexity** per stage: Big-O and practical cost (network calls, latency, tokens, quota).
5. A **failure map:** symptom → layer → file/function to fix.
6. The **technique's precise name** (e.g. which RAG variant) and its purpose.
7. Measured results, design decisions, interview Q&A.

`docs/learning/CODE_FLOW.md` is the single consolidated reference for the whole system: system map, module dependency graph, call trees for every entry point, and the debugging map. Update it in the same commit as the code.

## Commands (Windows PowerShell, from the project root)
```powershell
.\.venv\Scripts\python.exe -m pytest                         # default: no live/eval tests
.\.venv\Scripts\python.exe -m pytest -m live                 # real API calls (uses quota)
.\.venv\Scripts\python.exe -m pytest -m "security and not live"
```

## Constraints
- Gemini free tier: chat 15 RPM / 500 RPD. Embeddings 100 RPM / 30K TPM / 1,000 RPD, **counted per text, not per request** (measured 2026-12-21). Cache everything.
- Never stage `.env` or `.cache/`. Synthetic data only.
