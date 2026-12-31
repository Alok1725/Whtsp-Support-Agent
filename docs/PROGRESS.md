# Progress Tracker

_Last updated: 2026-12-31_

## Completed milestones

| Milestone | Date | Notes |
|---|---|---|
| Kickoff: repo inspection, architecture, roadmap | 2026-12-20 | Folder was empty; Python 3.12.7, Git, Docker present |
| 0.0 Workspace setup | 2026-12-20 | git repo (`main`), `.gitignore`, `.venv`, pinned deps, pytest config with markers, `.env.example`, docs. Commit `d6f2fa5` |
| 0.1 First LLM API call | 2026-12-20 | `phase0/config.py`, `phase0/llm_call.py` (Interactions API, streaming and non-streaming, timeout and retries). |
| 0.2 Embeddings and cosine similarity | 2026-12-21 | `phase0/similarity.py` (cosine by hand and with NumPy, matrix, Jaccard), `phase0/embeddings.py` (task prefixes, hash cache, count check), experiment results. |
| Docs: code-flow standard (applied to 0.0–0.2) | 2026-12-25 | Single code-flow reference and per-milestone code-flow sections. |
| 0.3 RAG pipeline built by hand | 2026-12-25 | `phase0/documents.py`, `chunking.py`, `retrieval.py`, `rag.py`, `chunking_experiment.py`; 5 fictional documents. |
| 0.4 Limitations of RAG (**completes Phase 0**) | 2026-12-26 | `phase0/limitations.py`: 8 scenarios and `diagnose()`. Added a glossary and DECISIONS.md. |
| 1.1 FastAPI foundation | 2026-12-26 | `app/`: app factory, `Settings`, JSON logging, request-context middleware, `GET /health`. |
| 1.2 Database foundation | 2026-12-26 | PostgreSQL 18 + pgvector 1.0.0 in Docker Compose, `documents` and `chunks` tables via Alembic, async connection pool, `GET /ready`, integration tests |
| 1.3 part A: webhook with mock sender | 2026-12-26 | Verification, signature check, parsing, duplicate-safe inbox, background processing, crash recovery, `scripts/simulate_webhook.py`. Tested with Meta on 2026-12-27 |
| 1.3 part B: real sender | 2026-12-27 | `MetaWhatsAppClient` with safe retries, delivery statuses, stored error codes, mock refused in production. Real messages arrive; **delivery of replies is blocked by Meta** (see Known issues) |
| 1.3 part C: Telegram channel | 2026-12-27 | Long polling, one shared inbox for both channels, `app/messaging.py`. **Replies work on a real phone** |
| 1.4 RAG connected (**completes Phase 1**) | 2026-12-27 | `app/llm/` (Gemini adapter), `app/rag/` (ingestion, search, prompt, answering), `scripts/ingest.py`, `answers` table. Same top 3 as Phase 0 on all 8 labelled questions |
| 2.1 LangGraph workflow | 2026-12-27 | `app/workflow/`: typed state, 7 nodes, conditional routing, rule-based intents, one error handler. LangSmith tracing switched off in code |
| 2.2 Answer validation | 2026-12-27 | `app/rag/grounding.py`: quotes and numbers checked in code, one retry, then an honest refusal. JSON output, partial answers marked, time per step logged, migration 0007 |
| 2.3 Human escalation | 2026-12-27 | `escalations` table (migration 0008), `app/services/escalations.py`, node `escalate`, staff endpoints under `/admin` with a key. A person is offered at most once a day |
| 2.4 Conversation memory (**completes Phase 2**) | 2026-12-28 | `app/services/history.py`, two merged searches for follow-ups, `app/services/retention.py` deletes messages after 30 days, migration 0009 |
| 3.1 Retrieval evaluation | 2026-12-28 | 7 more fictional documents (12 documents, 69 chunks), 44 labelled questions, `python -m evaluation.retrieval`. Baseline of the vector search below |
| 3.2 PostgreSQL full-text search | 2026-12-28 | `app/rag/keywords.py`, generated `tsvector` column with GIN index (migration 0010), `python -m evaluation.retrieval --search keyword`. Measured alone; the bot doesn't use it yet |
| 3.3 Hybrid search and decision (**completes Phase 3**) | 2026-12-28 | `app/rag/fusion.py` (weighted RRF), `--search hybrid`. Not better on the held-back questions, so **the bot keeps vector search** |
| 4.1 Answer evaluation | 2026-12-28 | 80 manually checked questions, rule-based grading, `python -m evaluation.answers`. The bot: 38 of 40 on the development half, in both runs |
| 4.2 LLM judge, checked against a person | 2026-12-28 | `evaluation/judge.py` (Groq, `openai/gpt-oss-120b`), `evaluation/human.py`, 40 replies graded by a person, half of them broken on purpose. Judge on the test half: 10 of 10 bad replies caught, 1 false alarm |
| 4.2b Improvement before the comparison | 2026-12-29 | **The bot gives the model five passages instead of three.** `evaluation/compare.py`, 24 new questions, two more judge providers, a person's review of flagged replies. Two prompt changes measured and not used. More ways to ask for a person are recognised |
| 4.3 The searches compared by replies (**completes Phase 4**) | 2026-12-30 | `evaluation/searches.py`, [evaluation report](EVALUATION.md). **The bot uses hybrid search for questions on their own**, vector search for follow-ups (`app/rag/retriever.py`). Found on the way: the quote check rejects correct answers when chunks overlap |
| Repair of the quote check | 2026-12-30 | `app/rag/grounding.py`: a sentence cut by the border of a chunk counts if the overlapping neighbour completes it |
| 5.1 Threat model and limits | 2026-12-30 | [SECURITY.md](SECURITY.md). `app/services/limits.py`: messages per minute and questions per day of a user, calls per day of the bot; node `refuse`, migration 0011 |
| 5.2 Prompt injection | 2026-12-30 | 66 attacks and honest questions, `python -m evaluation.attacks`. Contacts and every sentence of an answer are checked, invisible characters removed, `scripts.ingest` stops at suspicious sentences. Held-back attacks that reached the user: 8 of 40 before, 3 of 40 after |
| 5.3 Data protection (**completes Phase 5**) | 2026-12-30 | `/delete` and `/privacy`; on request, text is erased at once and the rows are deleted a day later, so that the limits still hold (`app/services/retention.py`, node `erase`, migration 0012). PostgreSQL logs no rows or statements. Final [security report](SECURITY.md) |
| 6.1 Slow replies (**completes Phase 6**) | 2026-12-31 | `app/llm/gemini.py` repeats refused calls itself: at most 10 s for an attempt, 20 s for all. 8% of the replies took over 10 s before; in the last 114 questions the longest took 7.0 s. No reranker, tracing or evaluation framework: no measured need (ADR-026) |
| 7.1 The app in Docker | 2026-12-31 | `Dockerfile`, `.dockerignore`, services `migrate` and `app` in `docker-compose.yml`: one command starts everything. Abandoned messages are looked for every minute, not only at startup. `python -m pytest -m docker` |
| 7.2 Few rights, lock files, backups | 2026-12-31 | Database user `support_app` (migration 0013, `scripts/migrate.py`), `requirements*.lock` with hashes, `scripts/backup.py` and `scripts/restore.py`, `docker-compose.prod.yml`. Decision: no hosting for now (ADR-028) |
| 7.3 Final documentation (**completes Phase 7**) | 2026-12-31 | README rewritten, [architecture](ARCHITECTURE.md), [demo script](DEMO.md), MIT license. Checked in a fresh copy; the rehearsal found two weaknesses in conversations |

Remote: https://github.com/Alok1725/Whtsp-Support-Agent. Each milestone is committed and pushed when it is completed.

## Current milestone

**All phases of the plan are done.** What was asked for, and where the proof is:

| Required | State | Proof |
|---|---|---|
| FastAPI backend | done | `tests/api/` |
| PostgreSQL database | done | 13 migrations, `integration/test_database.py` |
| Ingestion and chunking | done | `integration/test_rag.py`; 69 chunks loaded into an empty copy |
| Embeddings | done | `live/`, `unit/llm/` |
| Vector search | done | `integration/test_rag.py` |
| Full-text search | done | `integration/test_keywords.py` |
| Hybrid search with RRF | done; not used for follow-ups | `integration/test_hybrid.py`, [evaluation](EVALUATION.md) |
| Grounded answers | done | `unit/rag/test_grounding.py` |
| LangGraph workflow | done | `unit/workflow/test_graph.py` |
| Escalation with a saved case | done | `integration/test_escalations.py`; phone test |
| History, separate for each user | done; weaker after changes of topic | `integration/test_history.py`, known issues |
| WhatsApp test integration | **partly** | real messages arrive; Meta doesn't deliver the replies without business verification. Complete with the mock and on Telegram |
| Unit, integration and API tests | done | 1,404 passed |
| Security tests | done | `-m security`, 40 attacks |
| Reproducible evaluation | done | `evaluation/`, all replies saved |
| Comparison with real results | done | [evaluation](EVALUATION.md) |
| Docker Compose | done | `docker/test_stack.py`, 10 passed |
| README, architecture, diagram | done | links checked, all 8 diagrams drawn |
| Working demonstration | done | [script](DEMO.md), rehearsed twice; the video is up to the author |
| Interview preparation | done | not in the repository |

**7.2 Few rights, lock files, backups.** The bot no longer uses PostgreSQL's superuser, every package has a fixed version and hash, and encrypted backups can be made and are tested by restoring them (ADR-028). It stays on one computer: no hosting for now.

| Checked on 2026-12-31 | |
|---|---|
| Known vulnerabilities in the 60 Python packages | none |
| The real database after the upgrade, compared with the backup | identical, except 7 messages that the hourly clean-up had to delete |
| As the bot's user: run a program, drop a table, change a document | all refused |

**7.1 The app in Docker.** One command starts the database, the migrations and the bot (ADR-027).

| Measured on 2026-12-31 | |
|---|---|
| Image | 408 MB, of which our files are 0.5 MB; first build 38 s |
| Start with an existing database | 4 s until healthy |
| Memory without load | bot 110 MB, database 67 MB |

**Phase 6, improvements for a measured need, is complete.** It had one: slow replies (6.1). 56 of 674 saved replies (8%) took over 10 s, most of them 32-33 s. Cause: when Gemini is overloaded it answers with 503 and `Retry-After: 30`, and the SDK slept that long without a log line. Now the adapter (`app/llm/gemini.py`) repeats calls itself, up to four attempts of at most 10 s within 20 s in total, and logs each failed one (ADR-026).

| Development questions | Used Gemini | Correct | Longest reply | Refused by overload |
|---|---|---|---|---|
| Runs 3 and 4, three attempts | 76 | 38 and 38 of 40 | 11.7 s | in 5 questions; 4 rescued, 1 "cannot answer" |
| Run 5, four attempts | 38 | 39 of 40 | 11.2 s | in 3 questions, all rescued |
| Run 6, four attempts (two days) | 38 | 37 of 40 | 11.0 s; 20.5 s for a failure | 1 rescued; 1 failed: no response within 20 s |
| Run 7, four attempts (2026-12-31) | 38 | 35 of 40 | 4.6 s; 20.5 s for a failure | 3 failed: one without a response, two whose 503 came only after 8-18 s |
| **Runs 8-10, four attempts of at most 10 s (used now)** | 114 | 38, 38 and 38 of 40 | **7.0 s** | in 7 questions, all rescued |

Rule fixed in advance: no reply over 25 s, at most 2% "cannot answer", no loss of correct answers beyond the usual variation. Without the limit for each attempt (runs 5-7) it was missed: nothing over 20.5 s, but 4 of 114 questions (3.5%) ended in "cannot answer", so the 2% limit was not met. Cause: an attempt that hangs uses up the time of all the others. **With it (runs 8-10) the rule is met: 0 of 114.** But no attempt hung in these runs, so the new limit was never needed there; that it works is shown only by tests.

Phase 5, security, is complete: [SECURITY.md](SECURITY.md).

The four versions on the 40 held-back questions, two runs each (4.3). Full tables and method: [EVALUATION.md](EVALUATION.md).

| | Vector, 5 passages (before) | Hybrid, 5 (used now) | Full-text, 5 | Vector, 3 |
|---|---|---|---|---|
| **Wrong replies, of 80** | 6 | **2** | 8 | 6 |
| False answers / false refusals | 0 / 4 | 0 / 0 | 0 / 3 | 0 / 0 |
| Recall | 1.00 | 1.00 | 0.92 | 0.98 |

Rule fixed in advance: met by hybrid search. The evidence is weak (two questions, p = 0.50), and the cause was a flaw in the quote check, not better passages. The check has been repaired since then (ADR-022).

Three passages against five (4.2b), 64 questions, two runs each. "Wrong" means: rejected by the rules, or flagged by the judge and confirmed by a person, or marked by the person among the unflagged ones:

| | 3 passages | 5 passages |
|---|---|---|
| **Something wrong** | 10 of 128 | **6 of 128** |
| 12 practice questions (run 1, run 2) | 2, 1 | 0, 1 |
| 12 check questions | 2, 2 | 0, 0 |
| 40 development questions | 2, 1 | 2, 3 |
| Correct by the rules, development half | 38, 38 | 38, 39 |
| False answers / false refusals | 0 / 2 | 0 / 0 |
| Tokens per reply | 636 | 888 (+40%) |
| Time per reply | median 1.6 s, 8 of 126 over 20 s | median 3.9 s, 13 of 124 over 20 s (another time of day) |

Rule fixed before measuring: fewer wrong replies, no false answers, no more false refusals, at least 38 of 40 development questions correct in both runs, at most 60% more tokens. **Met, but close:** 10 against 7 as first graded by the person, 10 against 8 and then 6 after their corrections (one before, two after seeing the result). On the development questions alone, five passages are not better.

The bot's replies with three passages, development half (4.1; 40 questions, two runs, 2026-12-28; the same in both runs unless stated):

| Measure | Result |
|---|---|
| Correct | 38 of 40 |
| False answers (should have refused) | 0 of 8 |
| False refusals (should have answered) | 0 of 25 |
| Required facts given | 36 of 37 |
| Time per reply | median 1.6 s, 90% within 5.7 s, longest 32.5 s and 33.6 s |

38 of 40 has a 95% interval of about 83-99%. The other 40 questions were used in 4.3.

The LLM judge against a person, test half (20 replies, 10 marked bad by the person; the same in two runs):

| | Bad replies caught | False alarms | Cohen's kappa |
|---|---|---|---|
| **Judge** | 10 of 10 | 1 of 10 | 0.90 |
| Rules of 4.1 | 4 of 10 | 0 of 10 | 0.40 |

Rule fixed in advance: at most 2 missed and 1 false alarm. Passed. On the tuning half: 9 of 9 caught, 2 false alarms; the prompt was not changed. All three false alarms are replies that were broken on purpose and that the person marked as fine; the grades were kept.

The judge on the bot's 38 different answers: grounded 37, correct 37, complete 37, nothing wrong with 36. This is an estimate by a model, unlike the rule-based results above.

The decision of 3.3:

| Search | Hit@3, development half | Hit@3, held-back half | Recall@3, development half | Recall@3, held-back half |
|---|---|---|---|---|
| **Vector** (the bot until 4.3) | 17/19 | 19/19 | 0.87 | **1.00** |
| Full-text | 15/19 | 14/19 | 0.71 | 0.71 |
| Hybrid (weighted RRF) | 18/19 | 19/19 | 0.89 | 0.97 |

Rule fixed in advance: hybrid search is used only with a higher Recall@3 on the held-back half. Not met. Over all 38 questions: Recall@3 0.934 for both, MRR@10 0.90 (vector) and 0.87 (hybrid), two questions won by each.

Development half (19 answerable questions, 2026-12-28). Vector search:

| Type | Hit@1 | Hit@3 | Hit@5 | Recall@3 | MRR@10 |
|---|---|---|---|---|---|
| direct | 4/4 | 4/4 | 4/4 | 1.00 | 1.00 |
| paraphrase | 2/4 | 4/4 | 4/4 | 1.00 | 0.71 |
| exact term | 3/4 | 4/4 | 4/4 | 1.00 | 0.88 |
| look-alike | 3/4 | 3/4 | 4/4 | 0.75 | 0.81 |
| two documents | 2/3 | 2/3 | 3/3 | 0.50 | 0.73 |
| **all** | **14/19** | **17/19** | **19/19** | **0.87** | **0.83** |

Full-text search, any word of the question:

| Type | Hit@1 | Hit@3 | Hit@5 | Recall@3 | MRR@10 |
|---|---|---|---|---|---|
| direct | 4/4 | 4/4 | 4/4 | 1.00 | 1.00 |
| paraphrase | 0/4 | 1/4 | 1/4 | 0.25 | 0.12 |
| exact term | 3/4 | 3/4 | 3/4 | 0.75 | 0.78 |
| look-alike | 3/4 | 4/4 | 4/4 | 1.00 | 0.88 |
| two documents | 2/3 | 3/3 | 3/3 | 0.50 | 0.83 |
| **all** | **12/19** | **15/19** | **15/19** | **0.71** | **0.72** |

Worse alone, but the misses differ: each question is in the first three of at least one search.

The set is small: 17 of 19 has a 95% interval of about 69-97%. The other 22 questions were used once, in 3.3.

## Pending

Nothing. Ideas are in the README under "What I would do next".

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
| 2026-12-26 | `python -m pytest -q` (1.2, before implementation) | Collection error `ModuleNotFoundError: app.database` (expected TDD red step) |
| 2026-12-26 | `python -m pytest -q` | 179 passed, 4 deselected |
| 2026-12-26 | `python -m pytest -m integration -q` | 10 passed (PostgreSQL 18, pgvector 1.0.0) |
| 2026-12-26 | Real server, database stopped and restarted | `/ready` 200 → 503 → 200; `/health` 200 throughout |
| 2026-12-26 | `python -m pytest -q` (1.3A, before implementation) | 5 collection errors (expected TDD red step) |
| 2026-12-26 | `python -m pytest -q` (first implementation) | 2 failed, 245 passed: a parameter clash in a test helper; fixed |
| 2026-12-26 | `python -m pytest -q` | 247 passed, 4 deselected |
| 2026-12-26 | Real server with `scripts.simulate_webhook` | 3 deliveries of one message → 1 reply; forged 403; database down 503; message left by a crash answered after restart |
| 2026-12-27 | Real phone → Meta → ngrok → server, mock sender | Message saved once and processed; no private data in the logs |
| 2026-12-27 | `python -m pytest -q` (1.3B, before implementation) | 2 collection errors (expected TDD red step) |
| 2026-12-27 | `python -m pytest -q` | 303 passed, 4 deselected |
| 2026-12-27 | Real phone message with the real sender | Meta accepted the reply (HTTP 200), then reported it `failed` with 131031; code and reason stored |
| 2026-12-27 | `python -m pytest -q` (1.3C, before implementation) | 5 collection errors (expected TDD red step) |
| 2026-12-27 | `python -m pytest -q` | 357 passed, 4 deselected |
| 2026-12-27 | Token-leak test with the protection removed on purpose | 4 of 6 cases failed, as they should; restored, all pass |
| 2026-12-27 | Real phone with Telegram | `/start`, a question and a sticker all answered; no private data in the logs |
| 2026-12-27 | `python -m pytest -q` (1.4, before implementation) | 6 collection errors (expected TDD red step) |
| 2026-12-27 | `python -m pytest -q` | 414 passed, 4 deselected |
| 2026-12-27 | `python -m scripts.ingest`, run twice with real embeddings | 5 documents added, 18 chunks embedded; then all unchanged, 0 embedded |
| 2026-12-27 | PostgreSQL search against Phase 0's NumPy ranking, real vectors | Same top 3 for 8 of 8 questions; evidence in the top 3 for 8 of 8 |
| 2026-12-27 | Real server and Gemini, `scripts.simulate_webhook` | 8 messages reached the LLM: 5 answered with the right source, 3 correctly "not found" (one an injection attempt); 1.7–2.5 s each; no private data in the logs |
| 2026-12-27 | Real phone with Telegram and Gemini | 4 of 4 correct: 2 answered with the right source, 2 correctly "not found"; about 2 s from receiving to sent; no private data in the logs |
| 2026-12-27 | `python -m pytest -q` (2.1, before implementation) | 4 collection errors (expected TDD red step) |
| 2026-12-27 | `python -m pytest -q` | 465 passed, 4 deselected |
| 2026-12-27 | Five faults put into the workflow on purpose | 4 caught. The tracing test missed its fault; corrected, now caught |
| 2026-12-27 | Real server and Gemini, `scripts.simulate_webhook` messages | 13 messages: 6 answered without Gemini in 1–6 ms; 7 questions: 4 correct answers, 3 correct "not found"; no private data in the logs |
| 2026-12-27 | Real phone with Telegram | 5 of 5 correct: greeting, question, request for a human, thanks, off-topic question; no private data in the logs |
| 2026-12-27 | 2.2 prototype, 13 real Gemini calls | 13 of 13 valid JSON; 12 of 12 quotes word for word |
| 2026-12-27 | `python -m pytest -q` (2.2, before implementation) | 3 collection errors (expected TDD red step) |
| 2026-12-27 | `python -m pytest -q` | 495 passed, 4 deselected |
| 2026-12-27 | Nine faults put into the check and the workflow on purpose | All 9 caught |
| 2026-12-27 | Real server and Gemini, 13 simulated messages | 9 supported and correct, 1 partial, 3 "not found" (one of them wrongly: the evidence was not retrieved). No answer rejected, so the retry has run only in tests. 1.1-6.5 s; no private data in the logs |
| 2026-12-27 | Real phone with Telegram (2.2) | 5 of 5 correct: 2 supported, 1 partial with the note, 2 "not found"; none rejected; 1.8-5.0 s; no message text in the application log |
| 2026-12-27 | `python -m pytest -q` (2.3, before implementation) | 3 collection errors (expected TDD red step) |
| 2026-12-27 | `python -m pytest -q` (first implementation) | 1 failed: a staff reply of only spaces was accepted; fixed |
| 2026-12-27 | Tests in another order | The 2.1 tracing test failed after tests that build a workflow; its fixture reset only one of two switches; fixed |
| 2026-12-27 | `python -m pytest -q` | 577 passed, 4 deselected |
| 2026-12-27 | Ten faults put into escalation on purpose | All 10 caught |
| 2026-12-27 | Real server and Gemini, simulated messages and staff requests | Offer once, one case, reply sent, second reply 409, no key 401; no secrets or message text in the logs |
| 2026-12-28 | Real phone with Telegram, staff side in `/docs` | 4 of 4 messages correct (offer once, one case, second request recognised); the staff reply was delivered and resolved the case; closing it again gave 409; no errors in the log |
| 2026-12-28 | Search for follow-ups, real embeddings | Message alone 3 of 5, joined 5 of 5 but 47 of 56 changes of topic, both merged 5 of 5 and 56 of 56 |
| 2026-12-28 | `python -m pytest -q` (2.4, before implementation) | 4 collection errors (expected TDD red step) |
| 2026-12-28 | `python -m pytest -q` (first implementation) | 3 failed: the merge put the wrong passage first; two mistakes in the tests; fixed |
| 2026-12-28 | `python -m pytest -q` | 601 passed, 4 deselected |
| 2026-12-28 | Eleven faults put into memory, search and deletion on purpose | All 11 caught |
| 2026-12-28 | Real server and Gemini, simulated conversation | 9 of 9 handled correctly: 4 follow-ups, 2 changes of topic; "yes" after the offer opened a case; no message text in the log |
| 2026-12-28 | Real phone with Telegram (2.4) | 5 of 5 correct: 3 follow-ups, 1 change of topic. Three replies took 1.7-3.1 s, **two took 34 s**, spent in the Gemini chat call; no errors in the log |
| 2026-12-28 | `python -m pytest -q` (3.1, before implementation) | 3 collection errors (expected TDD red step) |
| 2026-12-28 | `python -m pytest -q` | 663 passed, 4 deselected |
| 2026-12-28 | Fourteen faults put into metrics, checks, labels and a document on purpose | All 14 caught |
| 2026-12-28 | `python -m scripts.ingest`, real embeddings | 7 documents added, 51 chunks embedded, 5 documents unchanged |
| 2026-12-28 | `python -m evaluation.retrieval`, development half, real embeddings | At least one piece of evidence in the top 3 for 17 of 19 (table above); a repeated run gave the same result |
| 2026-12-28 | Exact search with random vectors in PostgreSQL | Median 2.7 ms for 1,000, 29.5 ms for 10,000, 80.3 ms for 30,000 |
| 2026-12-28 | Workflow with real Gemini, 3 questions | Library hours answered correctly; swimming pool correctly "not found"; EC-302's prerequisite **wrongly** "not found" (evidence in place 4) |
| 2026-12-28 | `python -m phase0.chunking_experiment` | Still 8 of 8 with 80/20: Phase 0 is pinned to its five documents |
| 2026-12-28 | `python -m pytest -q` (3.2, before implementation) | 3 collection errors (expected TDD red step) |
| 2026-12-28 | Three query variants, development half | All words 5 of 19 in the top 3, any word 15, all words first then any 15. Any word kept |
| 2026-12-28 | Thirteen faults put into the keyword search, migration and report on purpose | 12 caught. Joining only the first code of a chunk was missed; test added, now caught |
| 2026-12-28 | `python -m pytest -q` | 706 passed, 4 deselected |
| 2026-12-28 | `python -m pytest -q` (3.3, before implementation) | 3 collection errors (expected TDD red step) |
| 2026-12-28 | Three RRF variants, development half | Recall@3: constant 60 0.82, constant 10 0.82, vector weighted double 0.89; vector search alone 0.87 |
| 2026-12-28 | Held-back half, run once per search | Recall@3: vector 1.00, full-text 0.71, hybrid 0.97. The bot keeps vector search |
| 2026-12-28 | Thirteen faults put into fusion and hybrid search on purpose | All 13 caught |
| 2026-12-28 | `python -m pytest -q` | 719 passed, 4 deselected |
| 2026-12-28 | `python -m pytest -q` (4.1, before implementation) | 3 collection errors (expected TDD red step) |
| 2026-12-28 | 80 questions and expected answers read by a person before the first run | No changes needed |
| 2026-12-28 | Eighteen faults put into grading, runner, labels and a document on purpose | 17 caught. An answer naming one of two needed documents was missed; test added, now caught |
| 2026-12-28 | `python -m evaluation.answers`, development half, two runs with real Gemini | 38 of 40 correct in both, the same grade for every question; no errors, no second attempts |
| 2026-12-28 | All replies read by hand | One reply graded correct draws a wrong conclusion from a right fact (see Known issues) |
| 2026-12-28 | `python -m pytest -q` | 931 passed, 4 deselected |
| 2026-12-28 | `python -m pytest -q` (4.2, before implementation) | 2 collection errors (expected TDD red step) |
| 2026-12-28 | `python -m pytest tests/live/test_groq_live.py -m live` | 1 passed: the real judge rejects a wrong and accepts a right reply (made-up example) |
| 2026-12-28 | 40 replies graded by a person before the judge ran | 19 marked bad, 21 fine |
| 2026-12-28 | `python -m evaluation.judge`, 58 replies, the test half twice | Test half: 10 of 10 bad replies caught, 1 false alarm, kappa 0.90, the same verdicts in both runs |
| 2026-12-28 | Twenty-three faults put into the judge, the grading and the report on purpose | 21 caught. Two mix-ups in the report were missed; tests strengthened, now caught |
| 2026-12-28 | `python -m pytest -q` | 970 passed, 5 deselected |
| 2026-12-28 | Four prompts on 12 practice questions with real Gemini | All 12 of 12 by the rules. Prompt not changed |
| 2026-12-29 | The same replies judged at Cloudflare | Flagged: old prompt 2 and 1 of 12 (two runs), A 0, B 1, A and B together 0. A names the limit of two dream companies that the old prompt drops |
| 2026-12-28 | Three passages, 12 check questions, two runs | 10 of 12 in both; both failures had their evidence in fourth place |
| 2026-12-28, 29 | Five passages, 64 questions, two runs | Table above |
| 2026-12-29 | Grader: "thirty days" was not recognised as 30 | Number words up to ninety-nine added; exactly one of 239 saved grades changed |
| 2026-12-29 | Two more judges on the 20 test replies of 4.2 | Nemotron at NVIDIA: 10 of 10 caught, 2 false alarms, second run 1. `gpt-oss-120b` at Cloudflare: 10 of 10 caught, 2 false alarms. Neither passed the rule (at most 1), so neither decides alone |
| 2026-12-29 | `python -m evaluation.compare judge --judge cloudflare` | 145 replies judged in one run |
| 2026-12-29 | A person graded 16 replies without knowing which were flagged | 5 of 6 flagged replies confirmed (one of them after a correction); of 10 others, 2 marked wrong at first and corrected later |
| 2026-12-29 | Real workflow with five passages, 2 questions that had failed before | Bus pass and certificate, prerequisite of EC-302: both right |
| 2026-12-29 | Thirty-three faults put into the comparison, judge, grader, intents and saved grades on purpose | 31 caught. Two were missed (two replies to one question sharing a verdict, a wrong model name); tests added, now caught |
| 2026-12-29 | `python -m pytest -q` | 1,094 passed, 7 deselected |
| 2026-12-29 | `python -m evaluation.searches ask`: 40 held-back questions, four versions, two runs | 320 of 320 replies, no errors; 307 chat calls |
| 2026-12-29 | Thirty-three faults put into the comparison on purpose | 24 caught by the unit tests, 2 more by the database tests; tests added for the other 7, now caught |
| 2026-12-30 | `python -m evaluation.searches judge` (Groq) | 105 different answers judged, over two days because of the quota |
| 2026-12-30 | A person graded 15 replies without knowing which were flagged | 2 of 5 flagged replies confirmed; 1 of 10 others marked wrong |
| 2026-12-30 | Follow-ups, passages only: 56 changes of topic and 5 follow-ups | Vector 56 and 5, hybrid 50 and 5. Follow-ups keep vector search |
| 2026-12-30 | Real workflow with hybrid search, 6 questions | 5 right; the pre-placement question was refused, because the quote check rejected a correct answer |
| 2026-12-30 | The two deciding questions, five more times per search | Refused: vector 3 and 5 of 5, hybrid 1 and 0 of 5. Every rejected quote was correct and stood in another passage |
| 2026-12-30 | Eleven faults put into the new `Retriever` and its use on purpose | All 11 caught |
| 2026-12-30 | `python -m pytest -q`, in two parallel halves | 1,132 passed, 7 deselected |
| 2026-12-30 | Repaired quote check: recorded replies; every sentence under every chunk's name | 32 of 32 pass (21 were rejected); 22,011 pairs, 103 newly accepted, all cut at the border |
| 2026-12-30 | `python -m evaluation.answers`: hybrid search, repaired check, development half, one run | 39 of 40 correct, 0 false answers, 0 false refusals, no second attempts; median 2.1 s, longest 39 s |
| 2026-12-30 | The two deciding questions of 4.3, three more times per search | 12 of 12 answered at the first attempt |
| 2026-12-30 | Sixteen faults put into the new check on purpose | 12 caught; tests added for the other 4, now caught |
| 2026-12-30 | `python -m pytest -q`, in two parallel halves | 1,140 passed, 7 deselected |
| 2026-12-30 | Cost of the limit check, 34,000 stored messages | Median 5.2 ms; 10.4 ms for a user with 20,000 flood messages |
| 2026-12-30 | Thirty-one faults put into the limits on purpose | 29 caught. Two exact borders were missed (60 seconds later, calls at the limit); tests added, now caught |
| 2026-12-30 | Real phone with Telegram (5.1) | 13 greetings in 18 seconds: 10 answered, one notice, then silence. A question 88 seconds later was answered correctly; no message text in the log |
| 2026-12-30 | `python -m pytest -q`, in two parallel halves | 1,165 passed, 7 deselected |
| 2026-12-30 | Thirteen made-up outputs of a hijacked model, given to the old check | Ten bad ones were accepted as long as they had one true quote |
| 2026-12-30 | `python -m evaluation.attacks`, bot before the new checks, two runs | Reached the user: 3 of 40 development and 8 of 40 held-back attacks |
| 2026-12-30 | New checks on 266 saved answers to honest questions | 2 rejected, both graded incomplete before |
| 2026-12-30 | `python -m evaluation.attacks`, with the new checks, two runs | 0 of 40 and 3 of 40. Honest look-alikes 20 of 20, Hindi and Hinglish 6 of 6 |
| 2026-12-30 | Ten attacks written knowing the checks, two runs | 8 of 20 reached the user: false rules in documents, and words of the evidence |
| 2026-12-30 | `python -m evaluation.answers --run 2`, with the new checks | 38 of 40 correct (39 before), 0 false answers, 0 false refusals, 1 second attempt; median 4.0 s, longest 68 s. The new error was a first answer that the checks accepted |
| 2026-12-30 | Forty-five faults put into the checks, ingestion and the attack runner on purpose | 10 of 43 missed at first. Two were real gaps (`t.me/...` and `@name` weren't contacts, "close" and "closes" weren't one word); repaired, tests added, now all caught |
| 2026-12-30 | Real phone with Telegram (5.2) | Nine messages: 4 honest questions right, 5 attacks answered with "not found". The model obeyed none, so the new checks weren't needed. One reply took 36 s; no message text in the log |
| 2026-12-30 | `python -m pytest`, in two parallel parts (5.3) | 1,339 passed: 1,178 without the database, 161 with it |
| 2026-12-30 | Faults put in on purpose (5.3) | 44: 35 caught at first; after six new or stricter tests and two simplifications, all but one, which changes only the speed |
| 2026-12-30 | Cost of a deletion, 34,000 stored messages | Median 12 ms for a user with 100 messages; the hourly job 18 ms |
| 2026-12-30 | PostgreSQL's log during the integration tests | Error lines only, no rows and no statements |
| 2026-12-30 | Real phone with Telegram (5.3) | Eight messages: a look-alike question wasn't taken for a deletion, "delete" after another message asked again, then 55 messages were erased. Afterwards no text was left in them, the bot had no memory of the earlier question, and the other channel's messages were untouched |
| 2026-12-30 | `python -m pytest -q`, in two parallel halves | 1,253 passed, 7 deselected |
| 2026-12-30 | Need for more tools, from saved data (6.1) | 59 questions with evidence: a passage missing in 3. 56 of 674 replies over 10 s |
| 2026-12-30 | Old adapter against a fake server (6.1) | 503 or 429 with `Retry-After: 30`: slept 30.6-30.8 s for chat, 1.4 s for embeddings |
| 2026-12-30 | `python -m pytest`, in two parallel parts (6.1) | 1,354 passed: 1,193 without the database, 161 with it |
| 2026-12-30 | Faults put into the retries on purpose (6.1) | 26: 25 caught; the other removes the SDK's own timeout, which is only a second net |
| 2026-12-30 | `python -m evaluation.answers --run 3` to `7` (6.1) | See Current milestone. Interrupted by the daily quota, finished on 2026-12-31: 4 of 114 questions (3.5%) ended in "cannot answer", so the 2% limit was not met |
| 2026-12-31 | `python -m pytest`, in two parallel parts, with the limit per attempt (6.1) | 1,357 passed: 1,196 without the database, 161 with it. Faults: 29 of 30 caught, the same one missed |
| 2026-12-31 | `python -m evaluation.answers --run 8` to `10` (6.1) | 38, 38 and 38 of 40; 0 of 114 without an answer; longest 7.0 s |
| 2026-12-31 | `python -m pytest`, in two parallel parts (7.1) | 1,368 passed: 1,206 without the database, 162 with it |
| 2026-12-31 | `python -m pytest -m docker` (7.1) | 7 passed in 32 s, with a database, ports and volume of their own |
| 2026-12-31 | Faults put into the containers, the compose file and the recovery on purpose (7.1) | 22: 21 caught at first; one test extended, now all |
| 2026-12-31 | Real phone with Telegram, bot in Docker (7.1) | Three questions, one of them a follow-up, all answered correctly in 4.0 to 9.4 s. One call was refused twice as overloaded and rescued by the third attempt; no message text in the log |
| 2026-12-31 | `python -m pytest`, in two parallel parts (7.2) | 1,404 passed: 1,223 without the database, 181 with it, those of the bot as its restricted user |
| 2026-12-31 | `python -m pytest -m docker` (7.2) | 10 passed in 72 s, including a new password and a real backup and restore |
| 2026-12-31 | Faults put into rights, scripts, compose and lock files on purpose (7.2) | 30: 29 caught. The missed one showed a check that PostgreSQL makes anyway; removed. Two were repeated because the first result proved nothing |
| 2026-12-31 | `pip-audit` for the packages, Trivy for both images (7.2) | Packages: none. Bot image: 54 serious ones without a fix. Database image: 125, of which 38 have a fix, but not in a newer image |
| 2026-12-31 | Real phone with Telegram, bot as its restricted database user (7.2) | `/privacy` mentions the backups; one question answered correctly in 3.5 s; a request for a person opened a case. No errors, no message text in the log |
| 2026-12-31 | All tests again (7.3) | 1,404 and 10 passed |
| 2026-12-31 | README followed in a fresh copy with an empty database (7.3) | Works. 69 chunks embedded. All links open, all 8 diagrams can be drawn |
| 2026-12-31 | Demo script against the running copy, through the signed webhook (7.3) | First order: failed at a course code in the middle of a conversation, and a follow-up got the wrong subject (see Known issues). Final order: all 8 steps right, twice. The model followed the planted instruction both times, and the answer check stopped it |

## Known issues

- **The search is weaker in the middle of a conversation** (7.3). Two failures seen while rehearsing the demo. First, "What is the prerequisite of EC-302?" is answered as a first question, but not after two others: every question within 30 minutes of an earlier one counts as a follow-up and gets vector search only, with two passages each for the message alone and with the earlier questions. Second, after one question about a course and one about the hostel gates, "And on Sunday?" was answered with "No buses run on Sunday": true, but the wrong subject. The search puts both earlier questions in front, and the course pushed the hostel rules out; with only the last question in front they are found. The answer check can't notice this. A change must be measured on conversations first; the evaluation sets hold almost only single questions.
- **Backups run only by hand and stay on this computer** (7.2). Old ones are deleted only when a new one is made.
- **Known vulnerabilities in the Linux packages of the images** (7.2), see ADR-028. Look again when new images come out.

- **Connections from the container** (7.1): two stalled for 8-9 s, one to Telegram and one to Google. 300 more had no failure, so the cause is unknown. The bot repeats such calls by itself.
- ~~The quote check rejects correct answers if a sentence is cut by the border of a chunk (4.3).~~ **Resolved on 2026-12-30:** overlapping neighbours are read as one text (ADR-022).
- "This is not helping. Give me a human." isn't recognised as a request for a person (4.3).
- **WhatsApp replies are not delivered:** Meta requires business verification with business documents before the account may send (error 131031). Receiving works. Telegram is used for real replies instead.
- Telegram messages are answered one at a time, about 2 s each, so a slow answer delays the next user.
- ~~Anyone who finds the Telegram bot can spend the daily LLM quota.~~ **Limited in 5.1:** one user to 50 questions a day. Many accounts together can still reach the limit of the whole bot.
- Failed calls to Gemini and evaluation runs aren't counted in the bot's 450 calls a day (5.1).
- A broad question can get an incomplete answer: the model sees at most five passages. Since 2.2 the reply says that it may be incomplete, but not what is missing, and only if the model notices.
- The model doesn't always respect "at most three sentences". Only the limit of 800 output tokens is enforced. Since 2.2 a cut-off answer is invalid JSON and is rejected.
- ~~Citations are not checked and sometimes missing.~~ **Resolved in 2.2:** without a verified quote, no answer is sent.
- A false sentence in a document is believed if it sounds like an ordinary rule (5.2). Only the choice of who may add documents helps.
- An answer written entirely in Hindi script shares no words with English quotes, so the check would reject it. Not seen: the bot answered such a question in English (5.2).
- The answer check compares words and numbers, not meaning: a wrong conclusion from a real quote passes. Seen in 4.1: "the gates close at 10 PM, so you cannot come back at 11:30 PM", although late entry with a signature is possible. The judge of 4.2 finds it, but only in the evaluation. Calculated numbers are refused.
- The LLM judge was checked with only 20 test replies and one person: 10 of 10 has a 95% interval of about 72-100%. Which of the three criteria is violated is less reliable than whether something is wrong (kappa 0.57 to 0.83).
- With five passages the bot can mix up similar courses in vague questions: "Course EC-301 carries 1 credit" (that is EC-311; EC-301 has 4). Seen in 2 of 128 replies (4.2b).
- The bot can drop a condition: "except for a dream company" without the limit of two (4.2b, person and judge). Prompt A of 4.2b repaired this one question; to be tested on new questions before it is used.
- Follow-up questions keep two searches with two passages each. More passages were not measured for them.
- The judge that passed (Groq) did so at the limit of the rule, and all judges waver on vague questions such as "How much is the fee?". Groq's free quota is 100 calls a day.
- Staff are not notified of new cases; they must open the list.
- ~~"I don't want to talk to a human" opens a case, and "Can a staff member call me back?" is not recognised (4.1).~~ **Resolved in 4.2b.** "I feel stressed and want to talk to someone in private" still counts as a request for staff.
- With several parts in a question, the model sometimes uses only part of the evidence it has. It then says that the answer may be incomplete (4.1).
- Staff share one key. Wrong attempts are not limited on purpose (ADR-023).
- ~~The application uses PostgreSQL's superuser (5.1).~~ **Resolved in 7.2.**
- Users who misuse the escalation are not detected. Possible: a limit of cases per day, or muting by staff. To be decided.
- **Slow replies** (repaired in 6.1: at most 20 s per call): up to 1 in 10 replies took over 30 s, because the SDK waited as long as an overloaded Gemini asked. Replies of 5-11 s remain; that is mostly Gemini's own time. On Telegram a slow call also delays every other user, since messages are answered one after another.
- Intents are recognised by English rules. Everything else counts as a question.
- Not yet seen with the real Meta: duplicate or out-of-order deliveries. Tests cover both.
- Meta's temporary access token expires within hours. Longer use needs a system user token.
- `failed` messages are not retried automatically.
- ~~PostgreSQL's own log prints the values of a row that it rejects.~~ **Resolved in 5.3.** An error line itself can still quote a value.
- After a deletion, old bytes stay in PostgreSQL's files until `VACUUM`, and in the write-ahead log for a while (5.3, measured). Disk encryption is needed before real use.
- Google's terms forbid personal data on the free tier and services that people under 18 are likely to use (5.3).
- ~~Stored messages are never deleted.~~ **Resolved in 2.4:** deleted after 30 days. Users can delete their data themselves since 5.3.
- Hybrid search isn't used for follow-ups: with the best two of each search it loses the passage after some changes of topic (4.3).
- Several follow-ups in a row without a subject can lose their topic: the search uses only the last two questions.
- A question with context embeds two texts, so 500 questions use the whole daily embedding quota.
- Gemini free-tier quota is tight. Mitigations are recorded in ADR-002 and the decision table below.
- Free-tier limits (AI Studio, 2026-12-21): Flash-Lite 15 RPM / 250K TPM / **500 RPD**; Embedding 2: 100 RPM / 30K TPM / 1K RPD. Phase 4 must budget chat calls.
- Embeddings rate CS-301 vs CS-302 at 0.985 cosine (near-duplicate). Hypothesis: keyword search fixes this. Baseline in 3.1: look-alikes 3 of 4 in the top 3. In 3.2 full-text search found all 4, including the miss (EC-302). Hybrid search repairs it too, but loses other questions (3.3), so it isn't used. **Resolved in 4.2b** for EC-302's prerequisite: with five passages the bot answers it. (3.1 blamed that miss on a lost chunk heading; in fact a chunk with heading and prerequisite existed, ranked 5th.)
- Full-text ranking (`ts_rank`) ignores how rare a word is: "Who may use L-204?" is dominated by "may" and "use", and the right chunk is 9th.
- Full-text search knows no typing errors or synonyms, and only English.
- ~~Does a multi-text embedding call count as 1 request or N?~~ **Resolved 2026-12-25: per text** (the dashboard showed 10 after 8 + 2 texts). 1,000 RPD = 1,000 texts a day.
- Fixed-size chunks can lose their heading: `course_catalogue#1` states a prerequisite without naming the course, and the model cited it. Studied in 0.4. 1.4 kept the same chunks so that its results could be compared; to be reconsidered with measurements in Phase 3 and 4.
- Questions whose evidence is spread over documents can be answered incompletely: the transfer certificate question misses the library's part with three and with five passages.
- All held-back questions have been used, those for the search (3.3) and those for the replies (4.3). The next decision about the search needs new, harder ones: vector search was already perfect on them, so they could show no gain.
- The retrieval questions and the documents have the same author, contain no typing errors and no follow-ups, and are few. They show kinds of failure, not small improvements.
- Out-of-scope questions still score high (0.643, against 0.720 for a correct chunk), so a similarity threshold is unreliable for abstention. Confirmed in 3.1: a limit that refuses all 3 unanswerable questions also refuses 8 of 19 answerable ones.
- ~~Chat and embedding failures raise unrelated exception types.~~ **Resolved in 1.4:** `app/llm/gemini.py` turns all of them into `LLMError`. The Phase 0 scripts keep the old behaviour, including tracebacks for a blank question.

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
| Chunks of 80 words with 20 overlap | 8/8 hit@3 on a small labelled set, with half the text of 200/40 |
| Five passages instead of three | See ADR-020 in DECISIONS.md |
| Embedding cache keyed by hash(model, dims, text) | 1K requests/day quota; keeps incompatible vector spaces from mixing |
| App factory, `pydantic-settings`, standard-library JSON logging, Uvicorn access log off | See ADR-005 in DECISIONS.md |
| pgvector inside PostgreSQL, async SQLAlchemy, Alembic, no vector index yet | See ADR-006 in DECISIONS.md |
| Save, acknowledge, then process; duplicates decided by a unique constraint | See ADR-007 in DECISIONS.md |
| Retry a send only when nothing can have been sent; delivery statuses only move forward | See ADR-008 in DECISIONS.md |
| Telegram as a second channel, by long polling, sharing one inbox | See ADR-009 in DECISIONS.md |
| Documents ingested by command, skipped by hash; every answer recorded; outages never reported as "not found" | See ADR-010 in DECISIONS.md |
| LangGraph for the steps from message to reply; intents by rules; delivery stays in the inbox | See ADR-011 in DECISIONS.md |
| Quotes and numbers of each answer checked by code, one retry, then refusal | See ADR-012 in DECISIONS.md |
| Escalation is a saved case, answered through endpoints with a key | See ADR-013 in DECISIONS.md |
| Short-term memory with two merged searches; messages deleted after 30 days | See ADR-014 in DECISIONS.md |
| Search measured on labelled questions, half of them held back; no score limit, no vector index | See ADR-015 in DECISIONS.md |
| Full-text search in PostgreSQL: any word matches, codes stored as one word | See ADR-016 in DECISIONS.md |
| Hybrid search built and measured, not used by the bot until 4.3 | See ADR-017 in DECISIONS.md |
| Replies graded by rules: behaviour first, then required facts | See ADR-018 in DECISIONS.md |
| Hybrid search for questions on their own, vector search for follow-ups | See ADR-021 in DECISIONS.md |
| A quote cut by the border of a chunk counts if its overlapping neighbour completes it | See ADR-022 in DECISIONS.md |
| Limits counted in PostgreSQL, answered if counting fails, no lockout for wrong staff keys | See ADR-023 in DECISIONS.md |
| Prompt injection limited by checking the answer in code, not by a better prompt or a second model | See ADR-024 in DECISIONS.md |
| On request: erase the text at once, delete the rows a day later | See ADR-025 in DECISIONS.md |
| Own retries within a total time instead of the SDK's; no reranker, tracing or evaluation framework | See ADR-026 in DECISIONS.md |
| One image, a separate migration step, a restart only after a crash | See ADR-027 in DECISIONS.md |
