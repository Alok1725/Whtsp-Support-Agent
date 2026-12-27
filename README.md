# AI-Powered WhatsApp Support Agent

A WhatsApp support assistant for a college helpdesk. It answers questions from the college's own documents using Retrieval-Augmented Generation (RAG) with hybrid search (pgvector + PostgreSQL full-text search, fused with Reciprocal Rank Fusion). It checks whether each answer is grounded in the retrieved evidence, and escalates to a human administrator when it is not confident.

> **Status:** early development. Phases 0 (fundamentals) and 1 (backend) are complete, and Phase 2 (workflow) has begun. The bot answers questions from the documents with vector search in PostgreSQL, checks the quoted evidence and the numbers of each answer before sending it, and names its source. Otherwise it says that it could not find or confirm an answer. It works on Telegram; WhatsApp receives real messages, but Meta delivers replies only for verified businesses. Hybrid search and escalation to a human are planned, not built. See [docs/PROGRESS.md](docs/PROGRESS.md).
> This README grows as each feature is actually built and tested.

## How a message is answered

A [LangGraph](https://github.com/langchain-ai/langgraph) workflow decides what to say (`app/workflow/graph.py`):

```mermaid
graph LR
    message --> validate
    validate -->|/start, sticker, too long| fixed[fixed reply]
    validate --> classify
    classify -->|greeting, thanks, wants a human| fixed
    classify -->|question| retrieve --> prepare --> generate --> check
    check -->|rejected, once| generate
    check --> respond
```

The model returns quotes and an answer as JSON. `check` (`app/rag/grounding.py`) uses no LLM: every quote must be in the source it names, word for word, and every number in the answer must come from a quote or from the question. It cannot detect a wrong conclusion drawn from a real quote.

If a step fails, the user is told that the bot is unavailable, and the message is stored as failed.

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

## Phase 0: RAG by hand

```powershell
python -m phase0.rag "When do the hostel gates close on Sunday?"
python -m phase0.chunking_experiment   # compare chunk sizes (no chat calls)
python -m phase0.limitations           # reproduce and diagnose RAG failures (8 chat calls)
```

The documents in `data/college_docs/` are fictional.

## Run the database and web server

In `.env`, set `APP_ENV=development`, your `GEMINI_API_KEY`, and values of your choice for `POSTGRES_PASSWORD`, `WHATSAPP_VERIFY_TOKEN` and `WHATSAPP_APP_SECRET`. With Docker Desktop running:

```powershell
docker compose up -d --wait
python -m alembic upgrade head
python -m scripts.ingest               # load data/college_docs; run again after editing them
python -m uvicorn --factory app.main:create_app --reload --reload-dir app
```

`http://127.0.0.1:8000/health` returns `{"status":"ok"}`; `/ready` also checks the database; `/docs` is available in development only.

Questions and document passages are sent to Google's Gemini API, so use made-up data only.

**Telegram:** create a bot with [@BotFather](https://t.me/BotFather), set `TELEGRAM_BOT_TOKEN` in `.env`, restart the server and message the bot. No public address is needed.

**WhatsApp:** send a signed test message, as Meta would, from a second terminal:

```powershell
python -m scripts.simulate_webhook "When does the hostel close?"
```

By default a mock sender is used: nothing is sent, and the answer is stored in the `inbound_messages` table. To use a real WhatsApp test number, set `WHATSAPP_SENDER=meta`, `WHATSAPP_ACCESS_TOKEN`, `WHATSAPP_PHONE_NUMBER_ID` and the app's own `WHATSAPP_APP_SECRET` in `.env`. Meta must reach the server at a public HTTPS address, for example with `ngrok http 8000`:

1. In the Meta App Dashboard, set the callback URL to `https://<your-address>/webhooks/whatsapp` with your verify token, and subscribe to `messages`.
2. Subscribe the app to the WhatsApp account: `POST https://graph.facebook.com/v27.0/<account ID>/subscribed_apps`. Without this, no messages arrive.

## Running tests

```powershell
python -m pytest                          # default: everything except live-API and eval tests
python -m pytest -m integration            # needs the database running
python -m pytest -m unit                  # unit tests only
python -m pytest -m "security and not live"  # security tests only
python -m pytest -m live                  # real external API calls (consumes quota)
```
