# AI-Powered WhatsApp Support Agent

A WhatsApp support assistant for a college helpdesk. It answers questions from the college's own documents using Retrieval-Augmented Generation (RAG) with hybrid search (pgvector + PostgreSQL full-text search, fused with Reciprocal Rank Fusion). It checks whether each answer is grounded in the retrieved evidence, and escalates to a human administrator when it is not confident.

> **Status:** early development. Phase 0 (fundamentals) is complete; Phase 1 has a web server, a PostgreSQL + pgvector schema and a signed WhatsApp webhook with a mock sender. It is not yet connected to Meta or to the RAG pipeline. See [docs/PROGRESS.md](docs/PROGRESS.md).
> This README grows as each feature is actually built and tested.

## Documentation

- [Progress tracker](docs/PROGRESS.md): milestones, test log, decisions
- [Decision records](docs/DECISIONS.md): why the main technical choices were made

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

## Run the database and web server

In `.env`, set `APP_ENV=development`, and values of your choice for `POSTGRES_PASSWORD`, `WHATSAPP_VERIFY_TOKEN` and `WHATSAPP_APP_SECRET`. With Docker Desktop running:

```powershell
docker compose up -d --wait
python -m alembic upgrade head
python -m uvicorn --factory app.main:create_app --reload --reload-dir app
```

`http://127.0.0.1:8000/health` returns `{"status":"ok"}`; `/ready` also checks the database; `/docs` is available in development only.

Send a signed test message, as Meta would, from a second terminal:

```powershell
python -m scripts.simulate_webhook "When does the hostel close?"
```

## Running tests

```powershell
python -m pytest                          # default: everything except live-API and eval tests
python -m pytest -m integration            # needs the database running
python -m pytest -m unit                  # unit tests only
python -m pytest -m "security and not live"  # security tests only
python -m pytest -m live                  # real external API calls (consumes quota)
```
