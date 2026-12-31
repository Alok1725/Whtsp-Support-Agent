# AI Support Agent with RAG, Measured Retrieval and Human Escalation

A chat bot for a college helpdesk. It answers students' questions **only from the college's own documents**, checks every answer in code before sending it, names its source, and hands over to a person when it can't confirm an answer.

FastAPI · PostgreSQL with pgvector and full-text search · LangGraph · Google Gemini · Docker

> **Status:** complete as a portfolio project, not in use by a real college. It works on Telegram. WhatsApp receives real messages, but Meta delivers replies only for verified businesses. All documents are fictional.

[Architecture](docs/ARCHITECTURE.md) · [Demo](docs/DEMO.md) · [Evaluation report](docs/EVALUATION.md) · [Threat model](docs/SECURITY.md) · [Decisions](docs/DECISIONS.md) · [Progress and test log](docs/PROGRESS.md)

## The problem

A helpdesk answers the same questions again and again, and the answers are spread over long documents. A language model alone would answer quickly, but it doesn't know this college's rules and invents plausible ones. For fees and deadlines, **a confident wrong answer is worse than none**.

So this project is less about getting a model to answer than about knowing when it shouldn't, and about measuring that.

## What it does

- **Answers with proof.** The model must quote its evidence. Code checks that each quote is really in the source, and that numbers, links and sentences in the answer are covered by the evidence. Otherwise it tries once more, and then hands over to a person.
- **Finds passages by meaning and by words.** Vector search and full-text search, fused with Reciprocal Rank Fusion, in one PostgreSQL. Within a running conversation it uses vector search only.
- **Understands follow-ups** such as "And on Sunday?", from the same user's last 30 minutes.
- **Hands over to people.** The case is saved first and announced afterwards. Staff read and answer it through protected endpoints, and the reply arrives in the user's chat.
- **Protects users and quota.** Limits per user, `/privacy`, `/delete`, deletion after 30 days, no message text in logs.
- **Survives failures.** Repeated deliveries are answered once, messages interrupted by a crash are picked up again, and overloads of the model are bridged within 20 seconds.

## How it works

```mermaid
graph LR
    user([Student]) <--> tg[Telegram]
    user <--> wa[WhatsApp]
    tg <-->|long polling| app
    wa <-->|signed webhook| app
    staff([Staff]) -->|/admin with key| app
    subgraph Docker
        app[FastAPI bot<br/>LangGraph workflow] <--> db[(PostgreSQL<br/>messages, cases<br/>chunks, vectors, words)]
    end
    app <-->|embeddings, answers| llm[Google Gemini]
    docs[College documents] -->|scripts.ingest| db
```

What happens to one question:

```mermaid
graph LR
    message --> validate --> classify
    classify -->|greeting, /privacy| fixed[fixed reply]
    classify -->|wants a person| escalate
    classify -->|limit reached| refuse
    classify -->|question| retrieve --> prepare --> generate --> check
    check -->|rejected, once| generate
    check --> respond
    respond -->|rejected twice| escalate
```

This is a **workflow, not an autonomous agent**: code chooses each step, and the model has no tools. The [architecture document](docs/ARCHITECTURE.md) explains the RAG pipeline, hybrid search, the tables and what happens when something fails.

## Results

Everything below was measured, with rules fixed before the results were seen. The question sets are small and written by the author, so read them as evidence, not as proof.

| Question | Result |
|---|---|
| Does it answer correctly? | **38 of 40** development questions in each of the last three runs |
| Does it answer when it shouldn't? | 0 of 8 unanswerable or off-topic questions |
| Which search gives fewer wrong replies? 40 held-back questions, twice | hybrid **2 of 80**, vector 6, full-text 8 |
| How often does a prompt injection reach the user? 20 held-back attacks, twice | 8 of 40 before the output checks, **3 of 40** after |
| Can an LLM judge replace a person? 20 test replies | it caught 10 of 10 bad replies, with 1 false alarm |
| How long does a reply take? 114 questions | longest **7.0 s**; before, 8% of the replies took over 10 s |

**The most useful finding was a surprise.** Hybrid search won, but not by finding better passages: both searches found all the evidence. The bot's own check had rejected two correct answers, because neighbouring passages overlap and the model named the wrong one of the two. The check is repaired, so the searches are probably equal now. The [evaluation report](docs/EVALUATION.md) has the method, all numbers and their limits.

## Technology

| Part | Choice | Why |
|---|---|---|
| Backend | Python 3.12, FastAPI, SQLAlchemy (async), Alembic | many slow network calls at once; typed; versioned tables |
| Storage and search | PostgreSQL 18 with pgvector and `tsvector` | one database for messages, cases, vectors and words |
| Workflow | LangGraph | branches, one retry and one error handler, visible as a graph |
| Models | `gemini-3.5-flash-lite`, `gemini-embedding-2` | free tier; behind an interface, so replaceable |
| Evaluation | own programs, and a judge from another provider | the bot's model doesn't grade itself |
| Operation | Docker Compose, lock files with hashes | one command, the same everywhere |

Not used, because nothing measured showed a need: Redis, Kafka, a separate vector database, a reranker, LangChain's RAG components. The reasons are in the [decision records](docs/DECISIONS.md).

## Start it

Needs only Docker Desktop.

1. Copy `.env.example` to `.env` and set `GEMINI_API_KEY` ([Google AI Studio](https://aistudio.google.com/apikey)), `POSTGRES_PASSWORD` and `POSTGRES_APP_PASSWORD` (two values of your choice) and `TELEGRAM_BOT_TOKEN` (from [@BotFather](https://t.me/BotFather)).
2. Then:

```powershell
docker compose up -d --build --wait               # database, then migrations, then the bot
docker compose run --rm ingest                    # load the documents: once, and after changing them
docker compose logs -f app                        # what the bot is doing
docker compose down                               # stop; the data stays in a volume
```

3. Write to your bot. No public address is needed. The [demo script](docs/DEMO.md) has good questions, and shows how to try it **without Telegram**.

Questions and passages are sent to Google's Gemini API, so use made-up data only. The documents are part of the image: after editing them, run the first two commands again. The bot answers as long as the computer is on; it restarts after a crash, but not by itself when Docker starts. Don't run it twice with the same Telegram token.

### Settings

All settings are explained in [.env.example](.env.example). The important ones:

| Setting | Effect |
|---|---|
| `GEMINI_API_KEY` | without it, the bot runs but says that it can't answer |
| `TELEGRAM_BOT_TOKEN` | switches Telegram on |
| `ADMIN_API_KEY` | switches the staff endpoints on; at least 16 characters |
| `APP_ENV` | `production` (default) hides `/docs`; `development` shows it |
| `USER_MESSAGES_PER_MINUTE`, `USER_QUESTIONS_PER_DAY`, `BOT_CALLS_PER_DAY` | limits: 10, 50 and 450 |
| `WHATSAPP_SENDER` | `mock` (default) only stores replies, `meta` sends them |

**On a server** that others can reach, add `-f docker-compose.yml -f docker-compose.prod.yml` after `docker compose`. That sets production mode and closes the database's port. HTTPS needs a proxy in front, such as Caddy; Telegram alone needs none.

## API

| Endpoint | Purpose |
|---|---|
| `GET /health` | the process runs |
| `GET /ready` | it can work: the database answers too |
| `GET /webhooks/whatsapp` | Meta's check of the address, with the verify token |
| `POST /webhooks/whatsapp` | messages and delivery reports, signed by Meta (HMAC-SHA256) |
| `GET /admin/escalations` | unfinished cases, oldest first |
| `GET /admin/escalations/{id}` | one case with the user's recent messages |
| `POST /admin/escalations/{id}/reply` | send an answer to the user's chat and resolve the case |
| `POST /admin/escalations/{id}/close` | resolve it without a message |

The staff endpoints need the header `X-Admin-Key` and exist only if `ADMIN_API_KEY` is set. With `APP_ENV=development`, `http://127.0.0.1:8000/docs` shows everything interactively.

## Security

The [threat model](docs/SECURITY.md) lists each threat with its control, its test and what is still open. In short: signed webhooks, secrets that can't be printed, conversations separated in SQL, escaped prompts, output checks in code, a database user that can't change documents or tables, containers without root rights, and packages fixed by hash.

**Prompt injection is reduced, not solved.** A false sentence in a document that sounds like an ordinary rule is believed, so the bot is only as trustworthy as the people who add documents.

## Development

Requires Python 3.12 and Git. Commands are for Windows PowerShell.

```powershell
python -m venv .venv
.\.venv\Scripts\Activate.ps1
python -m pip install --require-hashes -r requirements-dev.lock
Copy-Item .env.example .env            # then fill in the values

docker compose up -d --wait db         # only the database
python -m scripts.migrate              # tables, and the bot's database user
python -m scripts.ingest               # load data/college_docs
python -m uvicorn --factory app.main:create_app --reload --reload-dir app
```

If activation fails with "running scripts is disabled", run once: `Set-ExecutionPolicy -Scope CurrentUser RemoteSigned`

### Tests

```powershell
python -m pytest                             # 1,404 tests; those with the database are skipped if it is off
python -m pytest -m docker                   # builds and tests the real containers
python -m pytest -m "security and not live"  # security tests only
python -m pytest -m live                     # real Gemini calls, uses quota
python -m evaluation.answers                 # AI evaluation, about 40 chat calls
python -m uv tool run pip-audit -r requirements-dev.lock --disable-pip   # known vulnerabilities
```

Deterministic code was written test first. To see whether the tests notice mistakes, faults were put into the code on purpose; the [test log](docs/PROGRESS.md#test-log) shows what was caught and what was missed.

### WhatsApp

Without an account at Meta, a script sends a signed message, as Meta would. It needs `WHATSAPP_VERIFY_TOKEN` and `WHATSAPP_APP_SECRET` with values of your choice:

```powershell
python -m scripts.simulate_webhook "When does the hostel close?"
```

For a real test number, set `WHATSAPP_SENDER=meta`, `WHATSAPP_ACCESS_TOKEN`, `WHATSAPP_PHONE_NUMBER_ID` and the app's own `WHATSAPP_APP_SECRET`. Meta must reach the server at a public HTTPS address, for example with `ngrok http 8000`. In the Meta App Dashboard, set the callback URL to `https://<your-address>/webhooks/whatsapp` and subscribe to `messages`. Then subscribe the app to the WhatsApp account with `POST https://graph.facebook.com/v27.0/<account ID>/subscribed_apps`; without this, no messages arrive.

### Backups

Needs a `BACKUP_KEY` in `.env` (`.env.example` shows how to make one) and the running database.

```powershell
python -m scripts.backup          # an encrypted copy in .cache/backups; deletes copies older than 7 days
python -m scripts.restore         # practice: restores the newest, compares the numbers of rows, removes it again
python -m scripts.restore --keep  # for real: into the new database support_restored
```

- **Keep a copy of `BACKUP_KEY` and of the files somewhere else.** Without the key no backup can be opened, and copies on the same disk don't help if the disk breaks.
- Nothing runs by itself. Old copies are deleted only when a new one is made, so run it every day, for example with the Windows Task Scheduler.
- After a real restore, set `POSTGRES_DB=support_restored` in `.env` and start again. The old database stays. Data that users deleted after the backup is back and must be deleted again.

### Repository

| Folder | Content |
|---|---|
| `app/` | the bot: `api`, `workflow`, `rag`, `llm`, `services`, `telegram`, `whatsapp`, `database` |
| `evaluation/` | labelled questions, attacks, graders, and all saved results |
| `tests/` | unit, API, integration, container and live tests |
| `scripts/`, `migrations/` | loading documents, backups, simulated webhook; versions of the tables |
| `phase0/` | the first step: RAG by hand with NumPy, without a framework or database |
| `data/college_docs/` | 12 fictional documents |

## Limitations

- **Small, self-written evaluation.** One author wrote documents, questions, attacks and checks. Real students ask differently.
- **The check compares words, not meaning.** A wrong conclusion drawn from a true quote passes.
- **Weaker in the middle of a conversation.** After an earlier question, the search has fewer passages and no full-text part, so course codes can be missed, and a short follow-up after two different topics can get an answer about the wrong one.
- **WhatsApp replies aren't delivered** without Meta's business verification.
- **One answer at a time on Telegram,** and one copy of the bot. A slow answer delays the next user.
- **Not hosted.** It runs on one computer, and backups start by hand.
- **Not ready for real students.** Missing are staff accounts instead of one shared key, a paid model contract (the free tier must not get personal data), encrypted storage and a look by somebody else. The [full list](docs/SECURITY.md#before-real-use).

## What I would do next

1. Collect real, anonymous questions and measure again. Everything else depends on that.
2. Build a test set of whole conversations and repair the search for follow-ups with it.
3. A Telegram webhook and several workers, so that users don't wait for each other. The database already gives each message to exactly one worker.
4. Notify the staff of new cases, and give them accounts.
5. A second model for longer outages, after testing its quality with the same evaluation.

## License

[MIT](LICENSE)
