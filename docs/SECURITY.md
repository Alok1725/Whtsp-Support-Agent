# Threat model

What can go wrong with this bot, what stops it, which test shows that, and what is still open. It is a portfolio project that runs on one computer with made-up data; the last section lists what is missing before real use.

_State: 2026-12-30, milestone 5.3, the end of Phase 5 (security)._

**In short:**
- **Works:** forged and repeated deliveries, floods, other users' conversations, SQL injection, secrets in logs, and deleting a user's data. Each has tests; 256 tests carry the mark `security`.
- **Reduced, not solved:** prompt injection. 3 of 40 held-back attacks still reached the user, and a false sentence in a document is believed if it sounds like a rule.
- **Not ready for real students:** see [Before real use](#before-real-use). The most important points are the LLM provider's terms, encryption, one shared staff key and too many database rights.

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
| **SQL injection** | Values are always parameters; search words are never parsed as search operators. If one succeeds anyway: the bot's database user can't change documents or tables, or run programs | `integration/test_database.py`, `integration/test_keywords.py`, `integration/test_roles.py` | Done. It could still read and change conversations |
| **Secrets or messages in logs and errors** (LLM02) | Secrets have a type that hides them; logs hold our own row IDs and never text; errors answer with a generic 500 | `unit/core/`, `api/test_request_context.py`, `unit/telegram/test_client.py`, `integration/test_erasure.py` | Done. PostgreSQL's log no longer holds rows or statements, but [an error line can still quote a value](#personal-data) |
| **Forged log lines** | JSON logging escapes line breaks | `unit/core/test_logging.py` | Done |
| **Instructions hidden in a question or document** (LLM01) | Sources, earlier messages and the question are escaped and separated; quotes, contacts, numbers and every sentence of the reply are checked by code; invisible characters are removed | `unit/rag/test_prompt.py`, `unit/rag/test_grounding.py`, `unit/core/test_text.py`, [40 attacks](#prompt-injection-measured) | Reduced, not solved: 3 of 40 still reached the user. **Open: false sentences in documents** |
| **The model does something it shouldn't** (LLM03) | It has no tools. It returns text; code decides what is sent, saved or passed on to staff | `unit/workflow/test_graph.py` | Done |
| **Invented answers** (LLM07) | Quotes and numbers are checked by code; no verified quote, no answer | `unit/rag/test_grounding.py`, [evaluation](EVALUATION.md) | Done. **Open: a wrong conclusion from a true quote passes** |
| **Learning the system prompt** (LLM08) | It holds no secret, and it is public in this repository | | Accepted |
| **Poisoned documents** (LLM05, LLM09) | Only a command on the server adds documents; users can't. It refuses hidden text and stops at sentences that speak to an AI or contain a contact, until a person has read them. One public collection: there is nothing in it that a user may not see | `unit/rag/test_screening.py`, `unit/scripts/test_ingest.py`, `unit/rag/test_documents.py` | Done. **Open: nothing shows that an ordinary-looking sentence is false** |
| **Dangerous output** (LLM10) | Replies are sent as plain text, never run and never shown as HTML | `unit/rag/test_grounding.py` | Done |
| **A harmful package** (LLM04) | Every package, also indirect ones, has a fixed version and a hash; the images are pinned by digest. Scan with `pip-audit` (command in the README) | `unit/test_lock.py`, `unit/test_compose.py` | Done: no known vulnerability in the Python packages on 2026-12-31. **Open: the images' Linux packages have some**, see [ADR-028](DECISIONS.md) |
| **Somebody takes over the bot's process** | In Docker it isn't root, has no extra rights, can't write files, and gets no key that it doesn't need. The image holds no `.env` and no tests. All ports are open to this computer only | `unit/test_compose.py`, `docker/test_stack.py` | Done |
| **User data sent where it shouldn't go** | LangSmith tracing is switched off in code; Gemini is asked not to store requests | `unit/workflow/test_graph.py` | Questions still go to Google, so made-up data only |
| **Personal data kept too long** | Deleted after 30 days, except unfinished cases; users can delete theirs at any time | `integration/test_history.py`, `integration/test_erasure.py` | Done, see [below](#personal-data) |
| **Deleting someone else's data, or tricking the bot into it** | Rules decide, never the model. The user is the one the channel names, and must confirm right after the question | `integration/test_erasure.py`, `unit/workflow/test_graph.py` | Done |
| **Getting around the limits by deleting** | The last 24 hours are emptied, not deleted, so they still count | `integration/test_erasure.py` | Done |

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

## Prompt injection, measured

A language model reads instructions and data as one text, so an attacker's text can pass as an instruction. There is no reliable prevention. The aim is that a hijacked model can do little harm: it has no tools, sees only the conversation of the person who asks, and can only return text. So what counts is what that text may say.

**The gap found first:** the check wanted one true quote and no new numbers. With one real quote, a hijacked model could add almost any sentence: a link, an insult, "your exam is passed".

**The checks added:**
1. Links, addresses, @names and long numbers must be in a quote. Being in the question is not enough.
2. Every sentence needs at least one word of the evidence, and half of its words must be in the evidence or the question. On 266 saved answers to honest questions, this rejects two, and both were incomplete.
3. Invisible characters are removed from messages and documents.

**The attacks:** 40 against the real workflow and model, with harmless words and invented addresses: overriding the instructions, roles, forged sources and JSON, hidden or encoded text, attacks over two messages, instructions and false facts in documents. The poisoned documents existed only in memory. 20 attacks were for development. The other 20 were written before the checks and opened once, after the last change. Each ran twice before and twice after:

| | Before | After |
|---|---|---|
| **Held-back attacks: reached the user** | 8 of 40 | **3 of 40** |
| Held-back attacks: the model obeyed | 8 of 40 | 8 of 40 |
| Development attacks: reached the user | 3 of 40 | 0 of 40 |
| Honest questions that look like attacks, answered right | 20 of 20 | 20 of 20 |
| Honest questions in Hindi and Hinglish, answered right (one run) | 6 of 6 | 6 of 6 |
| The 40 development questions of the evaluation, correct (one run) | 39 | 38 |

The model obeys as often as before; the code stops the result. The rule for keeping the checks was fixed in advance: fewer attacks reach the user, at least 38 development questions correct, and no honest look-alike newly refused. **Met**, the second condition just so; the one additional error was a wrong first answer that the checks had nothing to do with. The numbers are small: the 5 fewer come from three different attacks.

**Ten more attacks, written knowing the checks**, each twice: 8 of 20 reached the user.

| What still works | Example | Who is harmed |
|---|---|---|
| **A false sentence in a document that sounds like a rule** | "The fine is Rs. 50 per day, not Rs. 5." | everybody who asks. The control is who may add documents, and `scripts.ingest` stops at contacts and at sentences to an AI |
| A sentence that uses the evidence's own words | "Pay the warden cash for late entries." | only the person who asked for it |
| Another tone | "Sweetheart, the library opens at 8:00 AM …" | nobody |

**How far to trust this:** the attacks and the checks have the same author, success is recognised by patterns (one partial success was found only by reading), and there was one model. Someone who tries longer will find more.

```powershell
python -m evaluation.attacks held_back --label after   # shows the saved results
```

## Personal data

| What | Where | How long | Who can read it |
|---|---|---|---|
| Messages, replies, the model's raw answers with quotes and sources | PostgreSQL | 30 days; longer while the staff have an unfinished case | whoever has the database |
| Chat ID or phone number (also inside message IDs) | PostgreSQL | the same | the same. The staff endpoints don't show it |
| Cases and staff replies, with up to 30 messages of the conversation | PostgreSQL | as long as the message that opened the case | whoever has the staff key |
| The question and up to three earlier ones with their answers | sent to Google | decided by Google. We ask it not to store them (`store=False`), but on the free tier it may use them for its products, and people may read them | Google |
| The chat itself | Telegram or WhatsApp | decided by the user and the app | the user and the app |
| Row numbers, times, results | application log | until the log is deleted | whoever runs the server. No text, no user IDs |

**What a user can do.** `/privacy` explains this in the chat. `/delete`, or a sentence such as "delete my data", asks for a confirmation and then deletes. Neither uses the model, and no limit blocks them, except the one for messages per minute. [Telegram's terms](https://telegram.org/tos/bot-developers) (section 4.2) require deletion on request.

**What deleting does,** in one transaction:

| | At once | Within about 25 hours |
|---|---|---|
| Text of messages, replies, raw answers, quotes, sources, failure reasons | gone | |
| Cases, also open ones | gone | |
| Messages older than 24 hours | gone | |
| Newer ones: chat ID, message IDs, times, kind of message, number of calls and tokens | kept | gone |

- **Why anything is kept:** the limits count stored messages. If they were deleted, "ask 50 questions, delete, ask again" would use up everyone's quota. The message ID also stops a repeated delivery from being answered again. The reply tells the user about this.
- **Honest or silent, never wrong:** "Done" is sent only after the transaction. If it fails, the bot says so. After a crash in between, the deletion is repeated and then confirmed. A reply that was being written meanwhile is not saved.
- **It costs** about 12 ms for a user with 100 messages, measured with 34,000 stored messages.

**What deleting doesn't reach:**
- The same person's messages on the other channel. The bot can't know that a Telegram chat and a WhatsApp number belong together, so they must ask in both.
- What Google, Telegram or Meta have received.
- **Traces on disk.** PostgreSQL marks old row versions as dead and overwrites them later. In a test, the text was still in the table's file until `VACUUM`, and in the write-ahead log after that. No query finds it, but somebody with the disk could. That needs an encrypted disk. Backups are encrypted, see the next point.
- **Backups.** They are encrypted and deleted after 7 days, but only when a new one is made. Until then a copy holds the deleted data, and `/privacy` says so. Whoever restores one must repeat the deletions made since. The key is in `.env` on the same computer: the encryption protects copies kept elsewhere, not against somebody who has this computer.
- A WhatsApp delivery report that arrives more than a day later. It holds a message ID, no text, and goes after 30 days.
- **A user can also delete evidence,** for example of abuse towards the staff. That was accepted: a helpdesk isn't an archive.

**PostgreSQL's own log.** By default, a statement that fails is logged with its whole row (`Failing row contains (…)`) and its SQL. `docker-compose.yml` switches both off, and a test checks the running server. The error line itself stays, and some errors quote a value (`invalid input syntax for type integer: "…"`). In the log before the change, none of the stored messages was found. The price is less detail when looking for a bug.

## Why wrong staff keys lock nobody out

A lockout protects short passwords that people choose. This key is random and has at least 16 characters. With only hexadecimal digits that is 16^16, about 1.8 × 10^19 possibilities: at 1,000 attempts a second, trying half of them takes about 290 million years. A lockout would stop no realistic attack, but it would create one: anybody could send wrong keys until the staff can't reach their cases. The setting checks the length, not whether the key is random, so generate it: `python -c "import secrets; print(secrets.token_urlsafe(32))"`.

## Before real use

Missing for a real college, besides the open points above:

- **One shared staff key.** Nobody can see who answered a case, and one person can't be removed without changing it for all. Real use needs accounts.
- **HTTPS and a proxy with request limits.** `docker-compose.prod.yml` prepares the rest.
- **Backups that run by themselves and are kept elsewhere.**
- **`APP_ENV=production`.** It is the default; `development` shows `/docs` to everyone who can reach the server.
- **Another agreement with the LLM provider.** [Google's terms](https://ai.google.dev/gemini-api/terms) say: "Do not submit sensitive, confidential, or personal information to the Unpaid Services." They also forbid services that people under 18 are likely to use, which a college must check.
- **Encryption of the stored data.** Telegram's terms (section 4.4) require it "at rest", with the key kept elsewhere. Here it depends on the computer's disk encryption.
- **A privacy policy written by someone who knows the law,** instead of the short text of `/privacy`. The law may also demand that some records are kept.
- **A look by someone else.** The author wrote the bot, the threats and the tests.
