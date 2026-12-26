# AI-Powered WhatsApp Support Agent

A WhatsApp support assistant for a college helpdesk. It answers questions from the college's own documents using Retrieval-Augmented Generation (RAG) with hybrid search (pgvector + PostgreSQL full-text search, fused with Reciprocal Rank Fusion). It checks whether each answer is grounded in the retrieved evidence, and escalates to a human administrator when it is not confident.

> **Status:** early development (Phase 0, fundamentals, complete). See [docs/PROGRESS.md](docs/PROGRESS.md).
> This README grows as each feature is actually built and tested.

## Documentation

- [Project brief](docs/PROJECT_BRIEF.md): full specification and working agreements
- [Progress tracker](docs/PROGRESS.md): milestones, test log, decisions
- [Code flow reference](docs/learning/CODE_FLOW.md): how every entry point executes, call by call, plus the debugging map
- [Glossary](docs/GLOSSARY.md) and [decision records](docs/DECISIONS.md)
- [Study notes](docs/learning/): per-milestone concepts, code flow, results, interview Q&A

## Setup (Windows / PowerShell)

Requires Python 3.11+ and Git.

```powershell
# 1. Create and activate a virtual environment
python -m venv .venv
.\.venv\Scripts\Activate.ps1

# 2. Install dependencies (runtime + test tools)
python -m pip install -r requirements-dev.txt

# 3. Create your local config from the template, then fill in values
Copy-Item .env.example .env
```

If activation fails with "running scripts is disabled", run once:
`Set-ExecutionPolicy -Scope CurrentUser RemoteSigned`

## Ask the documents a question

```powershell
python -m phase0.rag "When do the hostel gates close on Sunday?"
python -m phase0.chunking_experiment   # compare chunk sizes (no chat calls)
python -m phase0.limitations           # reproduce and diagnose RAG failures (8 chat calls)
```

The documents in `data/college_docs/` are fictional.

## Running tests

```powershell
python -m pytest                          # default: everything except live-API and eval tests
python -m pytest -m unit                  # unit tests only
python -m pytest -m "security and not live"  # security tests only
python -m pytest -m live                  # real external API calls (consumes quota)
```
