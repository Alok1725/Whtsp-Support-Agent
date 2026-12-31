# AI-Powered WhatsApp Support Agent

A WhatsApp support assistant for a college helpdesk. It answers questions from the college's own documents using Retrieval-Augmented Generation (RAG) with hybrid search in PostgreSQL: vector search (pgvector) and full-text search, fused with Reciprocal Rank Fusion. It checks whether each answer is grounded in the retrieved evidence, and escalates to a human administrator when it is not confident.

> **Status:** early development. Phases 0 (fundamentals), 1 (backend), 2 (workflow), 3 (search evaluation), 4 (evaluation of the replies), 5 (security) and 6 (improvements for a measured need) are complete. The bot answers questions from the documents, checks the quoted evidence and the numbers of each answer before sending it, and names its source. Otherwise it says so, and a person can take over: the case is saved, and staff answer it through protected endpoints. It works on Telegram; WhatsApp receives real messages, but Meta delivers replies only for verified businesses. See [docs/PROGRESS.md](docs/PROGRESS.md).
> This README grows as each feature is actually built and tested.

## How a message is answered

A [LangGraph](https://github.com/langchain-ai/langgraph) workflow decides what to say (`app/workflow/graph.py`):

```mermaid
graph LR
    message --> validate
    validate -->|/start, sticker, too long| fixed[fixed reply]
    validate --> classify
    classify -->|greeting, thanks, /privacy, /delete| fixed
    classify -->|deletion confirmed| erase
    classify -->|wants a human| escalate
    classify -->|question, daily limit reached| refuse
    classify -->|question| retrieve --> prepare --> generate --> check
    check -->|rejected, once| generate
    check --> respond
    respond -->|rejected twice| escalate
```

The model returns quotes and an answer as JSON. `check` (`app/rag/grounding.py`) uses no LLM: every quote must be in the source it names, word for word (or cut by its border and complete in the overlapping next one), every number in the answer must come from a quote or from the question, every link or phone number from a quote, and every sentence must share words with the evidence. It cannot detect a wrong conclusion drawn from a real quote.

If a step fails, the user is told that the bot is unavailable, and the message is stored as failed.

## Conversation memory

Follow-ups such as "And on Sunday?" are understood. The inbox loads the same user's last three questions and replies from the last 30 minutes. Two vector searches are merged: the message alone, and the message with the two previous questions in front. Earlier replies help to understand the question, but never count as evidence.

## Personal data

- **Kept for 30 days:** messages, replies and resolved cases are deleted after that. The conversation of a user with an unfinished case is kept until it is closed.
- **Deleted on request:** a user sends `/delete` and confirms. Their messages, the replies and their cases are deleted at once. For about a day, the bot keeps when they wrote, but not what, because the limits count it.
- **Explained in the chat:** `/privacy` says what is stored, who can read it, and that questions go to Google.

What this doesn't reach, and what is missing before real use: [threat model](docs/SECURITY.md#personal-data).

## Limits

So that nobody can flood the bot or use up the LLM quota of everyone: 10 messages a minute and 50 questions in 24 hours per user, and 450 chat calls in 24 hours for the whole bot. They can be changed in `.env`. Whoever reaches one is told once, not for every message. After a daily limit, asking for a person still works.

The [threat model](docs/SECURITY.md) lists what else can go wrong, which test covers it, and what is still open.

## Prompt injection

The bot was attacked with 40 prompt injections in messages and documents, half of them held back until the end. Of the held-back ones, run twice, 8 of 40 reached the user before the last three checks were added and 3 of 40 after. All honest look-alike questions were still answered. This reduces the problem and doesn't solve it: a false sentence in a document that sounds like an ordinary rule is still believed, so the bot is only as trustworthy as the people who add documents. Loading documents stops at suspicious sentences until a person has read them. Details: [threat model](docs/SECURITY.md#prompt-injection-measured).

## Human escalation

A case is opened when a user asks for a person, or when an answer could not be confirmed twice. The bot says that it passed the request on only after the case is saved. If nothing was found, it offers a person, at most once a day per user.

Staff use these endpoints, for example at `/docs` in development. They need the header `X-Admin-Key` and exist only if `ADMIN_API_KEY` is set:

| Endpoint | Purpose |
|---|---|
| `GET /admin/escalations` | unfinished cases, oldest first |
| `GET /admin/escalations/{id}` | one case with the user's recent messages |
| `POST /admin/escalations/{id}/reply` | send an answer to the user's chat and resolve the case |
| `POST /admin/escalations/{id}/close` | resolve it without a message |

## Measuring the search

`evaluation/retrieval_questions.json` holds 44 labelled questions of six types, each with the exact evidence it needs. These commands score a search on the development half. They need the database and ingested documents, and make no chat calls:

```powershell
python -m evaluation.retrieval                    # vector search
python -m evaluation.retrieval --search keyword   # full-text search
python -m evaluation.retrieval --search hybrid    # both, fused
```

Hit@3 counts questions with at least one needed piece of evidence in the first three passages; Recall@3 is the share of all needed pieces. Each half has 19 answerable questions, over 69 chunks:

| Search | Hit@3, development half | Hit@3, held-back half | Recall@3, development half | Recall@3, held-back half |
|---|---|---|---|---|
| **Vector** | 17/19 | 19/19 | 0.87 | **1.00** |
| Full-text | 15/19 | 14/19 | 0.71 | 0.71 |
| Hybrid (weighted RRF) | 18/19 | 19/19 | 0.89 | 0.97 |

The hybrid variant was chosen on the development half. The rule for using it was fixed before the held-back half was opened: a higher Recall@3 there. It was not met. Over all 38 questions both have a Recall@3 of 0.93 and win two questions each against the other. The set is small and self-written, and vector search was already perfect on the held-back half, so it could show no gain. The replies were compared later, [with another result](#which-search-gives-the-best-replies).

## Measuring the replies

`evaluation/answer_questions.json` holds 80 questions of ten types, checked by a person before the first run: facts, everyday wording, codes and typing errors, two documents, vague, unanswerable, off-topic and misleading ones. The bot's real workflow answers them, with the five best passages for the model, and rules grade the behaviour and the required facts:

```powershell
python -m evaluation.answers                   # the bot; about 40 chat calls; continues where it stopped
python -m evaluation.answers --search vector   # vector search, as in the table
```

| Development half, 40 questions, two runs | |
|---|---|
| Correct | **38 and 39 of 40** |
| Answered although it should have refused | 0 of 8 |
| Refused although it should have answered | 0 of 25 |
| Time per reply | median 3.8 and 3.1 s; 9 of 76 took over 30 s (known issue) |

With 40 self-written questions the 95% interval is about 83-99%. All replies are in `evaluation/results/`.

### Does the reply mean the right thing?

Rules can't see a wrong conclusion drawn from a right fact. For that, a second model from another provider (`openai/gpt-oss-120b` at Groq) judges the saved replies: grounded in the passages, correct, complete? The judge itself was tested first. A person graded 40 replies without being told which 20 were broken on purpose, and half of the 40 were kept for the test:

| Test half, 20 replies | Bad replies caught | False alarms | Cohen's kappa |
|---|---|---|---|
| **LLM judge** | 10 of 10 | 1 of 10 | 0.90 |
| Rules alone | 4 of 10 | 0 of 10 | 0.40 |

In that milestone (4.2, three passages per question), the judge found nothing wrong with 36 of the bot's 38 different answers, and it found a wrong conclusion that the rules had accepted. Limits: 20 test replies (10 of 10 has a 95% interval of about 72-100%), one person, and errors written by the author.

```powershell
python -m evaluation.human        # a person grades the replies
python -m evaluation.judge test   # needs GROQ_API_KEY; a finished run is only shown again
```

The bot itself never calls the judge.

### Three passages or five?

Two of the new questions failed with three passages because their evidence was in fourth place. So the bot was measured with three and five passages on the same 64 questions, 24 of them new, twice each. Rules graded every reply, a judge flagged suspicious ones, and a person decided about the flagged ones without knowing which they were. The rule for switching was fixed before five passages were measured:

| 128 replies each, vector search | 3 passages | 5 passages (used now) |
|---|---|---|
| **Something wrong** | 10 | **6** |
| in 48 replies to the 24 new questions | 7 | 1 |
| in 80 replies to the 40 development questions | 3 | 5 |
| Refused although the documents have the answer | 2 | 0 |
| Tokens per reply | 636 | 888 |

**This is a close result, not a proof.** Five passages find what three miss, but twice they mixed up similar courses in vague questions. Nearly identical replies sometimes got different verdicts. The person corrected three of 16 grades, two of them after seeing the result; as first graded it was 10 against 7. On the 40 held-back questions it was a tie, 6 wrong each. Two changes of the prompt were measured first. The rules saw no difference, so the prompt stayed as it was; later the judge found that one of them repaired a dropped condition in one question, which is worth another test.

```powershell
python -m evaluation.compare passages --judge cloudflare   # shows the saved comparison
```

### Which search gives the best replies?

The 40 questions held back until then, twice for each version. The rule was fixed before the first was asked: a version replaces the bot's search only with fewer wrong replies in both runs, at least three fewer in total, and no more false answers or false refusals.

| 80 replies each | Vector (the bot before) | **Hybrid (used now)** | Full-text | Vector, 3 passages |
|---|---|---|---|---|
| **Wrong replies** | 6 | **2** | 8 | 6 |
| Refused although the documents have the answer | 4 | 0 | 3 | 0 |
| Answered although it should have refused | 0 | 0 | 0 | 0 |
| Share of the evidence found | 1.00 | 1.00 | 0.92 | 0.98 |

**Hybrid search met the rule, but not by finding better passages.** The difference is two questions (p = 0.50). In both, the bot's own check rejected correct answers, because the model copied a sentence correctly and named the overlapping neighbour passage as its source. Hybrid search avoided most of that by a different order of the passages. The check has been repaired since then, so the two are probably equal now; that needs new questions to measure. Follow-ups still use vector search, which was better there.

Method, all numbers and limits: [evaluation report](docs/EVALUATION.md).

```powershell
python -m evaluation.searches report   # shows the saved comparison
```

## Documentation

- [Evaluation report](docs/EVALUATION.md): which search gives the best replies
- [Threat model](docs/SECURITY.md): attacks, controls, tests, open gaps
- [Progress tracker](docs/PROGRESS.md): milestones, test log, decisions
- [Decision records](docs/DECISIONS.md): why the main technical choices were made

## Start everything with Docker

Needs only Docker Desktop. Copy `.env.example` to `.env` and set `GEMINI_API_KEY`, `POSTGRES_PASSWORD` and `POSTGRES_APP_PASSWORD` (two values of your choice) and `TELEGRAM_BOT_TOKEN` (from [@BotFather](https://t.me/BotFather)). Then:

```powershell
docker compose up -d --build --wait               # database, then migrations, then the bot
docker compose run --rm ingest                    # once, and after changing the documents
docker compose logs -f app                        # what the bot is doing
docker compose down                               # stop; the data stays in a volume
```

The documents are part of the image, so after editing them run the first command again, then the second. The bot answers as long as this computer is on. It restarts after a crash, but not by itself when Docker starts. Don't run it a second time outside Docker: Telegram allows one receiver per bot.

The container runs without root rights on a read-only file system, and gets only the settings it needs. The bot has a database user of its own (`support_app`): it reads the documents, reads and writes messages and cases, and can do nothing else. It doesn't know the owner's password. The port is open to this computer only. `python -m pytest -m docker` tests the containers with a database of their own.

**On a server** that others can reach, add the file `docker-compose.prod.yml`. It switches to production settings and closes the database's port. HTTPS needs a proxy in front, such as Caddy; Telegram alone needs none.

```powershell
docker compose -f docker-compose.yml -f docker-compose.prod.yml up -d --build --wait
```

## Backups

Needs the setup for development below, a `BACKUP_KEY` in `.env` (`.env.example` shows how to make one) and the running database.

```powershell
python -m scripts.backup          # an encrypted copy in .cache/backups; deletes copies older than 7 days
python -m scripts.restore         # practice: restores the newest, compares the numbers of rows, removes it again
python -m scripts.restore --keep  # for real: into the new database support_restored
```

- **Keep a copy of `BACKUP_KEY` and of the files somewhere else.** Without the key no backup can be opened, and copies on the same disk don't help if the disk breaks.
- Nothing runs by itself. Old copies are deleted only when a new one is made, so run it every day, for example with the Windows Task Scheduler.
- After a real restore, set `POSTGRES_DB=support_restored` in `.env` and start again. The old database stays. Data that users deleted after the backup is back and must be deleted again.

## Setup for development (Windows / PowerShell)

Requires Python 3.11+ and Git.

```powershell
# 1. Create and activate a virtual environment
python -m venv .venv
.\.venv\Scripts\Activate.ps1

# 2. Install dependencies (runtime + test tools)
python -m pip install --require-hashes -r requirements-dev.lock

# 3. Create your local config from the template, then fill in values
Copy-Item .env.example .env
```

If activation fails with "running scripts is disabled", run once:
`Set-ExecutionPolicy -Scope CurrentUser RemoteSigned`

`requirements*.txt` list what we chose; the `.lock` files hold every package with version and hash, and are what gets installed. How to write them again is explained in `requirements.txt`. To look for known vulnerabilities:

```powershell
python -m uv tool run pip-audit -r requirements-dev.lock --disable-pip
```

## Phase 0: RAG by hand

```powershell
python -m phase0.rag "When do the hostel gates close on Sunday?"
python -m phase0.chunking_experiment   # compare chunk sizes (no chat calls)
python -m phase0.limitations           # reproduce and diagnose RAG failures (8 chat calls)
```

The documents in `data/college_docs/` are fictional.

## Run the web server outside Docker

In `.env`, set `APP_ENV=development`, your `GEMINI_API_KEY`, and values of your choice for `POSTGRES_PASSWORD`, `POSTGRES_APP_PASSWORD`, `WHATSAPP_VERIFY_TOKEN` and `WHATSAPP_APP_SECRET`. With Docker Desktop running:

```powershell
docker compose up -d --wait db         # only the database
python -m scripts.migrate              # tables, and the bot's database user
python -m scripts.ingest               # load data/college_docs; run again after editing them
python -m uvicorn --factory app.main:create_app --reload --reload-dir app
```

`http://127.0.0.1:8000/health` returns `{"status":"ok"}`; `/ready` also checks the database; `/docs` is available in development only.

Questions and document passages are sent to Google's Gemini API, and in the evaluation to Groq and Cloudflare, so use made-up data only.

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
