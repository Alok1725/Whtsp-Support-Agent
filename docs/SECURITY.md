# Threat model

What can go wrong with this bot, what stops it, which test shows that, and what is still open. It is a portfolio project that runs on one computer with made-up data; the last section lists what is missing before real use.

_State: 2026-12-30, milestone 5.1. The answers to attacks on the model itself (prompt injection) and the handling of personal data are next and are marked as open below._

## What is protected

| What | Why it matters |
|---|---|
| Conversations | Students may write personal things, and a user ID is a phone number or a chat ID |
| The answers | A wrong answer in the college's name does harm |
| The LLM quota | 500 chat calls and 1,000 embedded texts a day, for everyone together. Once spent, nobody gets an answer |
| Staff replies | They reach students as "Reply from the college staff" |
| Secrets | Gemini key, bot token, WhatsApp secrets, staff key, database password |

## Where untrusted input enters

| Entrance | Who can use it | What we may rely on |
|---|---|---|
| Telegram (we fetch the messages) | anyone who finds the bot | the chat ID and time come from Telegram; the text is untrusted |
| `POST /webhooks/whatsapp` | anyone on the internet | nothing, until Meta's signature over the raw body is checked |
| `/admin` | anyone on the internet | nothing, until the staff key is checked |
| Documents | whoever can run `scripts.ingest` on the server | chosen by the college, but their text is still untrusted for the model |
| Replies of the LLM | Gemini | nothing: a reply is data that is checked, never a command |

## Threats and controls

The numbers LLM01 to LLM10 are those of the [OWASP Top 10 for LLM applications, 2026](https://genai.owasp.org/llm2026/).

| Threat | Control | Shown by | State |
|---|---|---|---|
| **Flooding the bot, or using up everyone's quota** (LLM06, "denial of wallet") | Three limits, checked before anything that costs a call; at most 500 characters per question, 800 output tokens, two attempts | `integration/test_limits.py` | Done, see [below](#the-limits) |
| **Forged WhatsApp messages** | HMAC-SHA256 over the raw body, compared in constant time; without configured secrets the webhook is closed | `unit/whatsapp/test_signature.py`, `api/test_whatsapp_webhook.py` | Done |
| **The same delivery sent again** | A unique message ID: stored and answered once | `integration/test_inbox.py` | Done |
| **Huge or malformed bodies** | At most 4 MB, then schema validation; unreadable but signed bodies are acknowledged and dropped | `api/test_whatsapp_webhook.py` | Done |
| **Reading another user's conversation** (LLM02) | Memory is selected by channel and sender in SQL; the model has no way to ask for more | `integration/test_history.py` | Done |
| **Guessing the staff key** | At least 16 characters, compared in constant time; without a key the endpoints don't exist | `api/test_admin.py`, `unit/core/test_config.py` | Done; [no lockout on purpose](#why-wrong-staff-keys-lock-nobody-out) |
| **SQL injection** | Values are always parameters; search words are never parsed as search operators | `integration/test_database.py`, `integration/test_keywords.py` | Done |
| **Secrets or messages in logs and errors** (LLM02) | Secrets have a type that hides them; logs hold our own row IDs and never text; errors answer with a generic 500 | `unit/core/`, `api/test_request_context.py`, `unit/telegram/test_client.py` | Application log done. **Open: PostgreSQL's own log** (5.3) |
| **Forged log lines** | JSON logging escapes line breaks | `unit/core/test_logging.py` | Done |
| **Instructions hidden in a question or document** (LLM01) | Sources, earlier messages and the question are escaped and separated; the reply must be JSON with quotes that code finds in the sources | `unit/rag/test_prompt.py`, `unit/rag/test_grounding.py` | **Partly. Not yet attacked systematically** (5.2) |
| **The model does something it shouldn't** (LLM03) | It has no tools. It returns text; code decides what is sent, saved or passed on to staff | `unit/workflow/test_graph.py` | Done |
| **Invented answers** (LLM07) | Quotes and numbers are checked by code; no verified quote, no answer | `unit/rag/test_grounding.py`, [evaluation](EVALUATION.md) | Done. **Open: a wrong conclusion from a true quote passes** |
| **Learning the system prompt** (LLM08) | It holds no secret, and it is public in this repository | | Accepted |
| **Poisoned documents** (LLM05, LLM09) | Only a command on the server adds documents; users can't. One college, one public collection: there is nothing in it that a user may not see | | Accepted for now; hidden instructions are part of 5.2 |
| **Dangerous output** (LLM10) | Replies are sent as plain text, never run and never shown as HTML | `unit/rag/test_grounding.py` | Done |
| **A harmful package** (LLM04) | Exact versions of the direct dependencies | | **Open: indirect ones aren't pinned, no vulnerability scan** (Phase 7) |
| **User data sent where it shouldn't go** | LangSmith tracing is switched off in code; Gemini is asked not to store requests | `unit/workflow/test_graph.py` | Questions still go to Google, so made-up data only |
| **Personal data kept too long** | Deleted after 30 days, except unfinished cases | `integration/test_history.py` | **Open: users can't delete their data themselves** (5.3) |

Run them with `python -m pytest -m "security and not live"`. Not every test above carries that mark; the default `python -m pytest` runs all of them.

## The limits

| Limit | Default | Setting | What the user gets |
|---|---|---|---|
| Messages of one user, any kind | 10 in 60 seconds | `USER_MESSAGES_PER_MINUTE` | one notice, then silence until they slow down |
| Questions of one user | 50 in 24 hours | `USER_QUESTIONS_PER_DAY` | a notice, at most once an hour |
| Chat calls of the whole bot | 450 in 24 hours | `BOT_CALLS_PER_DAY` | the same, for everyone |

- **How:** a sliding window log. Messages are saved anyway, so the limiter counts rows in PostgreSQL. That is exact, survives a restart and needs no Redis. It costs about 5 ms per message, measured with 34,000 stored messages.
- **Greetings and requests for a person still work** after a daily limit, because they cost no call.
- **One notice, not one per message:** otherwise a flood in would make a flood out.
- **If counting fails, the message is answered** (fail open). The limits protect a quota, not private data, and a broken counter must not silence the bot.
- **Time is the time of sending.** Messages that waited while the bot was down don't count as a flood.

What they don't stop:

- Many accounts together: ten users with 50 questions each reach the limit of the whole bot. It then stops answering questions until calls leave the 24-hour window, but it doesn't run into errors or costs.
- Several messages processed at the same moment can pass a daily limit by a few. The 50 calls between 450 and Gemini's 500 are there for that.
- Failed calls to Gemini and evaluation runs aren't counted.
- Telegram messages are answered one after another, so one user's ten allowed questions delay the others.
- Requests with a bad signature or key are refused cheaply, but not limited. That is the job of a proxy in front of the server.

## Why wrong staff keys lock nobody out

A lockout protects short passwords that people choose. This key is random and has at least 16 characters. With only hexadecimal digits that is 16^16, about 1.8 × 10^19 possibilities: at 1,000 attempts a second, trying half of them takes about 290 million years. A lockout would stop no realistic attack, but it would create one: anybody could send wrong keys until the staff can't reach their cases. The setting checks the length, not whether the key is random, so generate it: `python -c "import secrets; print(secrets.token_urlsafe(32))"`.

## Before real use

Missing for a real college, besides the open points above:

- **One shared staff key.** Nobody can see who answered a case, and one person can't be removed without changing it for all. Real use needs accounts.
- **The application connects to PostgreSQL as its superuser.** It needs a role that can only read and write its own tables.
- **HTTPS, a proxy with request limits, encrypted backups** (Phase 7).
- **`APP_ENV=production`.** It is the default; `development` shows `/docs` to everyone who can reach the server.
- **A contract with the LLM provider** that allows personal data. The free tier isn't meant for it.
- **A look by someone else.** The author wrote the bot, the threats and the tests.
