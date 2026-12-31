# Architecture

How the bot is built and what happens to a message. The reasons for the choices are in the [decision records](DECISIONS.md), the measurements in the [evaluation report](EVALUATION.md), attacks and gaps in the [threat model](SECURITY.md).

**In one sentence:** a RAG system with hybrid retrieval, run as a fixed LangGraph workflow, that checks its answers in code and passes unconfirmed ones to a person.

## 1. The parts

```mermaid
graph TB
    subgraph channels [Channels]
        tg[Telegram<br/>long polling]
        wa[WhatsApp<br/>signed webhook]
    end
    subgraph bot [Bot: one Python process]
        inbox[Inbox<br/>save, claim, reply, recover]
        limiter[Limiter]
        workflow[LangGraph workflow]
        retriever[Retriever<br/>hybrid search]
        grounding[Answer check<br/>no LLM]
        cases[Escalations]
        cleanup[Retention<br/>hourly clean-up]
        admin[/admin endpoints/]
    end
    db[(PostgreSQL 18<br/>pgvector, tsvector)]
    gemini[Google Gemini]
    staff([Staff])

    tg --> inbox
    wa --> inbox
    inbox --> limiter
    inbox --> workflow
    workflow --> retriever
    workflow --> grounding
    inbox --> cases
    staff --> admin --> cases
    retriever --> gemini
    workflow --> gemini
    inbox --> db
    limiter --> db
    retriever --> db
    cases --> db
    cleanup --> db
```

| Part | File | Job |
|---|---|---|
| Channels | `app/telegram/`, `app/whatsapp/` | receive, check the signature, send. Both speak one interface (`app/messaging.py`) |
| Inbox | `app/services/inbox.py` | the life of a message, duplicates, crashes |
| Workflow | `app/workflow/graph.py` | decides what to say. Doesn't send or save anything |
| Retrieval | `app/rag/retriever.py`, `fusion.py` | finds the passages |
| Answer check | `app/rag/grounding.py` | compares the answer with its evidence |
| Model | `app/llm/gemini.py` | the only file that knows Gemini; retries and time limits |
| Escalations | `app/services/escalations.py` | cases for the staff |

**Why the workflow doesn't act:** it returns a wish ("pass this on", "delete this user's data"), and the inbox carries it out. So the part that works with a language model has no hands, and it can be tested without a database.

## 2. The path of a message

```mermaid
sequenceDiagram
    participant U as User
    participant C as Channel
    participant I as Inbox
    participant D as PostgreSQL
    participant W as Workflow
    participant G as Gemini

    U->>C: When do the hostel gates close?
    C->>I: store
    I->>D: INSERT, ignore a known message ID
    Note over C,D: Only now is it confirmed to Telegram or Meta
    I->>D: claim: received to processing
    I->>D: limits, earlier messages
    I->>W: reply(type, text, context)
    W->>G: embed the question
    W->>D: vector search and full-text search
    W->>G: passages and question
    G-->>W: JSON: quotes, then answer
    W->>W: check in code
    W-->>I: reply
    I->>C: send
    C->>U: 10 PM on weekdays ... Source: Hostel Rules
    I->>D: status, answer, quotes, tokens
```

**Saved before it is confirmed.** If the bot crashes after that, the message is still there. Whatever was being answered is claimed again after five minutes, at the latest a minute later.

**At least once, not exactly once.** A crash between sending and recording leads to a second reply. Exactly once isn't possible with an external service, and a repeated answer is better than none.

**No transaction is open while waiting** for Gemini or the channel. That takes seconds and would block a database connection.

| Step | Typical time |
|---|---|
| Greeting, `/privacy`, request for a person | a few milliseconds, no quota |
| Embedding the question | about 0.5 s |
| Both searches in PostgreSQL | under 0.1 s |
| Writing the answer | 1 to 3 s, at times more |
| Check in code | 1 to 2 ms |

## 3. RAG: from document to answer

**Loading** (`python -m scripts.ingest`), only when documents change:

```mermaid
graph LR
    md[12 documents] --> screen[screening<br/>hidden text, contacts,<br/>sentences to an AI] --> split[chunks of 80 words,<br/>20 overlap] --> embed[embedding<br/>768 numbers] --> tx[(one transaction)]
```

A hash per document shows what changed, so unchanged documents cost nothing. All embeddings are made before the transaction starts: if Gemini fails, nothing has changed.

**Answering:**

1. **Retrieve** the five best passages of 69.
2. **Prompt:** passages with IDs, earlier messages, the question. Everything is escaped, so no text can pose as an instruction by closing its block.
3. **Generate** JSON in this order: quotes, coverage (full, partial, none), answer. The evidence comes first, so the answer is written from it.
4. **Check**, without a model:

| The check | Stops |
|---|---|
| Each quote is in the source it names, word for word | invented evidence |
| Each number is in a quote or in the question | invented amounts, dates, times |
| Each link, address, @name or phone number is in a quote | contacts planted by an attacker |
| Each sentence shares words with the evidence | additions without proof |

5. **Rejected?** One more try with a hint about the problem. Rejected again: no answer, but a case for the staff.

**What the check can't see:** a wrong conclusion from a true quote, and a false sentence in a document.

## 4. Hybrid search

| | Vector search | Full-text search |
|---|---|---|
| Compares | meaning | words, with their endings removed |
| Strong at | other wording: "When am I locked out?" | codes such as EC-302 |
| Weak at | look-alike codes | other wording, typing errors |
| In PostgreSQL | `embedding <=> question` (cosine distance) | `search_words @@ query`, `ts_rank` |
| Index | none: exact, fast enough for 69 chunks | GIN |

The scores have different scales, so only the **places** count. Weighted Reciprocal Rank Fusion takes the best ten of each search:

```
score = 2 / (60 + place in vector search) + 1 / (60 + place in full-text search)
```

The weights 2 and 1 were chosen on development questions: with equal weights, full-text search pushed out good passages for questions in everyday wording.

**Follow-ups use vector search only,** once with the message alone and once with the two previous questions in front, two passages each. The first finds changes of topic, the second finds "And on Sunday?". In a separate check, hybrid search with two passages lost the evidence after 6 of 56 changes of topic, vector search after none.

**The price:** every question within 30 minutes of an earlier one counts as a follow-up, also a new one. A course code asked in the middle of a conversation then lacks the full-text search and can be missed. And after two different topics, "And on Sunday?" can be answered about the wrong one. Both were seen while rehearsing the [demo](DEMO.md), and aren't changed yet, because that needs a measurement.

## 5. Escalation

```mermaid
stateDiagram-v2
    [*] --> open: user asks for a person,<br/>or an answer was rejected twice
    open --> sending: staff reply
    sending --> resolved: channel accepted it
    sending --> open: channel refused it
    open --> resolved: closed without a message
    sending --> resolved: closed by staff
```

- **First saved, then said.** "I have passed your request on" is sent only after the row exists. If saving fails, the bot says so.
- **One unfinished case per user,** guaranteed by a partial unique index, even if two messages arrive at the same moment.
- `sending` keeps two staff members from answering the same case twice. If it is unclear whether a reply arrived, the case stays there until staff look into the chat and close it.

## 6. Tables

```mermaid
erDiagram
    documents ||--o{ chunks : "is split into"
    inbound_messages ||--o{ answers : "was answered by"
    inbound_messages ||--o| escalations : "opened"
    inbound_messages |o--o| message_deliveries : "reply ID, no foreign key"

    documents {
        bigint id PK
        text source_key UK
        text title
        text content_hash
    }
    chunks {
        bigint id PK
        bigint document_id FK
        int chunk_index
        text content
        vector embedding "768"
        tsvector search_words "generated"
    }
    inbound_messages {
        bigint id PK
        text channel
        text external_message_id "unique per channel"
        text body
        text status
        text intent
        text reply_text
        timestamptz erased_at
    }
    answers {
        bigint id PK
        bigint inbound_message_id FK
        text result
        jsonb evidence
        jsonb passages
        int attempts
        int duration_ms
    }
    escalations {
        bigint id PK
        bigint inbound_message_id FK
        text reason
        text status
        text reply_text
    }
    message_deliveries {
        text whatsapp_message_id PK
        text status
    }
```

Only the main columns are shown; all are in `app/database/models.py`. `answers` stores the passages, quotes, tokens and time of each answer, so a wrong one can be explained later.

**Two database users:** the owner runs migrations and loads documents. The bot's own user reads documents and works with messages, answers and cases; it can't change documents or tables.

## 7. When something fails

| Failure | What happens |
|---|---|
| The same message is delivered twice | the unique message ID ignores the second |
| The bot crashes while answering | Docker restarts it; the message is claimed again after five minutes |
| Gemini is overloaded (503) or slow | up to four attempts of at most 10 s, 20 s in total. Then an honest "I can't answer right now" |
| Gemini's quota is used up (429) | waits as long as Google says, or gives up at once if that is too long |
| The database is down | `/ready` returns 503; nothing is confirmed to Telegram or Meta, so they deliver it again |
| Counting the limits fails | the message is answered anyway |
| A migration fails | the bot doesn't start |
| Nothing is found | "I could not find this", and the offer of a person |

## 8. Start and operation

```mermaid
graph LR
    up[docker compose up] --> db[db<br/>healthy?] --> migrate[migrate<br/>tables and rights, once] --> app[app<br/>/ready?]
```

- Three background tasks run next to the web server: receiving from Telegram, picking up abandoned messages every minute, and deleting old data every hour.
- **One copy only,** because Telegram allows one receiver per bot. The claim in the database already lets several workers share the messages, so a webhook and more workers would be the next step.
- Logs are JSON lines with times, results and row numbers, never with the text of a message.
