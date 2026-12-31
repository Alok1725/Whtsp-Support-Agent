# Architecture Decision Records

Each record gives the context, the decision and its consequences. Smaller choices are listed in PROGRESS.md.

## ADR-001: Build RAG by hand before using a framework (2026-12-20)
- **Context:** The goal is to be able to explain and debug every stage.
- **Decision:** Phase 0 uses only Python, NumPy and the Gemini SDK.
- **Consequences:** More code to write, but every stage is visible and tested. LangGraph is considered in Phase 2, when the workflow needs state and branching.

## ADR-002: Gemini for chat and embeddings (2026-12-20)
- **Context:** One free account should cover both. Limits: 500 chat requests and 1,000 embedded texts a day.
- **Decision:** `gemini-3.5-flash-lite` for chat; `gemini-embedding-2` at 768 dimensions.
- **Consequences:** Embeddings are cached by content. Changing the embedding model means re-embedding everything. Provider calls will move behind an adapter in Phase 1.

## ADR-003: Fixed-size chunks of 80 words with 20 overlap, K = 3 (2026-12-25)
- **Context:** Four settings were compared on 8 questions.
- **Decision:** 80/20 reached 8/8 hit@3 with half the text of 200/40.
- **Consequences:** Chunks can lose their heading or cut a sentence (shown in 0.4). To be reconsidered in 1.4 and measured in Phase 4.

## ADR-004: Prefer "not found" over a guess (2026-12-26)
- **Context:** Without evidence the model invented fees. Similarity scores can't separate answerable from unanswerable questions reliably (0.643 against 0.720).
- **Decision:** A strict prompt with one fixed "not found" sentence that code can detect.
- **Consequences:** Some false abstentions, as shown in 0.4. Phase 2 sends them to a human. Phase 4 measures both error types.

## ADR-005: Web foundation: app factory, typed settings, own request logging (2026-12-26)
- **Context:** Phase 1 needs a server that tests can build repeatedly, and Meta's webhook verification puts a secret in the query string, which Uvicorn's access log records.
- **Decision:** `create_app(settings)` run with `--factory`; `pydantic-settings` with `APP_ENV` defaulting to production; JSON logs from the standard library; one pure ASGI middleware for request IDs, access logging and errors; Uvicorn's access log off.
- **Alternatives:** a global app object; `os.environ` by hand; `structlog`; `@app.middleware("http")` with an exception handler.
- **Consequences:** client IPs are not logged; exception messages are visible only in development.

## ADR-006: PostgreSQL with pgvector, async access, migrations (2026-12-26)
- **Context:** The app needs relational data (documents, later conversations and escalations), vector search and, in Phase 3, full-text search.
- **Decision:** One PostgreSQL 18 database with pgvector in Docker; SQLAlchemy with asyncpg; Alembic migrations; no vector index yet.
- **Alternatives:** a separate vector database; synchronous access; `create_all` instead of migrations; an HNSW index from the start.
- **Consequences:** search is exact and linear in the number of chunks; an index is added only if measured latency requires it. The embedding column is fixed at 768 dimensions.

## ADR-007: Webhook inbox: save, acknowledge, then process (2026-12-26)
- **Context:** Meta retries failed deliveries for up to 7 days, may deliver duplicates, and answering will take seconds once an LLM is involved.
- **Decision:** Verify the signature, insert with a unique message ID (`ON CONFLICT DO NOTHING`), return 200, then process in a background task. Workers claim rows atomically; startup recovers unfinished ones. Database errors return 503 so that Meta retries.
- **Alternatives:** answer before returning 200; Redis with Celery; checking for duplicates with a `SELECT`.
- **Consequences:** at-least-once processing, so a crash at the wrong moment can repeat a reply. Users are identified by Meta's user ID or phone number, because either can be missing.

## ADR-008: Sending replies and tracking delivery (2026-12-27)
- **Context:** Meta's send API documents no idempotency key, so a repeated request sends a second message. A 200 means "accepted"; the outcome arrives later as a status webhook, in no guaranteed order and possibly before the reply's ID is saved.
- **Decision:** Retry (after 1 s and 4 s) only when nothing can have been sent: no connection, or a refusal Meta describes as temporary. Record other failures with Meta's code. Keep statuses in their own table and only move them forward (`sent < delivered < read < failed`). The real sender must be selected with `WHATSAPP_SENDER=meta`; production refuses the mock.
- **Alternatives:** retry every failure; update the status on the inbox row; use the real sender whenever a token exists.
- **Consequences:** a timeout can leave a question without a reply, recorded as `failed`. Failed messages are not retried later. Seeing the full history of a message needs a join.

## ADR-009: Telegram as a second channel, by long polling (2026-12-27)
- **Context:** Meta doesn't deliver our WhatsApp replies without business verification, so the bot could not be shown answering on a phone. Telegram's bot documentation mentions no such requirement.
- **Decision:** Add Telegram beside WhatsApp. Receive with `getUpdates` (long polling) in a background task of the web app, and move the offset only after the messages are saved. Both channels share one inbox table with a `channel` column, one retry rule and one sender interface (`app/messaging.py`). Answer private chats only.
- **Alternatives:** a Telegram webhook (needs a public URL); replacing WhatsApp; a separate table per channel; a Telegram library.
- **Consequences:** no public address is needed for Telegram. Only one process may poll, so running several web workers would need a separate poller process. The bot token is part of Telegram's URLs, so the HTTP client's URL logging is switched off.

## ADR-010: Connecting RAG: ingestion, provider adapter, recorded answers (2026-12-27)
- **Context:** The Phase 0 pipeline kept its vectors in memory and ran as a script. The bot needs stored vectors, quota-friendly updates, and clear behaviour when the provider fails. The Gemini SDK raises unrelated exception types for chat, embeddings and network problems.
- **Decision:** Keep the method and chunks of Phase 0 so that results can be compared. Ingest with a command: a hash of text and settings per document decides what to embed, and all changes are applied in one transaction after the embeddings exist. Hide the SDK behind a `LanguageModel` interface with one error type. Tell users "not found" and "unavailable" apart, and store the latter as `failed`. Record the evidence, raw text, tokens and time of each answer.
- **Alternatives:** ingesting at startup; re-embedding everything; new chunking in the same step; a RAG framework; logging answers instead of storing them.
- **Consequences:** someone must run the command after editing a document. Stored questions and answers need a deletion rule before real use. Failed questions are not retried. Known weaknesses of the chunks remain until they can be measured.

## ADR-011: LangGraph workflow with rule-based intents (2026-12-27)
- **Context:** Phase 2 adds decisions between the steps: validate the answer, escalate, use the conversation. The free quota allows 500 chat calls a day. LangGraph brings LangSmith, which uploads runs if an environment variable is set.
- **Decision:** The steps from message to reply are nodes of a LangGraph state graph with conditional edges and one error handler. Intents (greeting, thanks, request for a human) are recognised by narrow rules; everything else is a question. The graph only decides the reply, and the inbox still delivers it. No checkpointer. Tracing is switched off in code.
- **Alternatives:** plain `if` statements; an autonomous agent that chooses tools; classification by an LLM or by embedding similarity; delivery as a node.
- **Consequences:** 18 more packages, about 1 s more at startup and 1-2 ms per message. LangGraph drops undeclared state fields silently, so a test checks every node. A crash repeats the whole run. Unusual wording of a greeting or request is treated as a question.

## ADR-012: Check quotes and numbers in code before sending an answer (2026-12-27)
- **Context:** The bot sent whatever the model wrote. Citations showed what the model claimed to have used, were sometimes missing, and an incomplete answer didn't say so. The free quota allows 500 chat calls a day.
- **Decision:** The model returns JSON (enforced with a schema): quotes first, then how much of the question they cover, then the answer. Code accepts the answer only if every quote is in the source it names, word for word, and every number comes from a quote, the title of a quoted document or the question. A rejected answer gets one retry that names the problem; after that the user is told that no answer could be confirmed. The result, problem, verified quotes and number of attempts are stored.
- **Alternatives:** a second LLM call as a judge; an entailment (NLI) model; a similarity threshold; removing only the unsupported sentences.
- **Consequences:** the check takes 1-2 ms and no quota, and can be tested without a network. It doesn't find wrong conclusions from real quotes or errors in the documents. Calculated numbers are refused. A retry costs one more chat call. Coverage is the model's own judgement.

## ADR-013: Escalation as a saved case, answered through protected endpoints (2026-12-27)
- **Context:** The bot recognised requests for a person but could only refuse them. A handover must really be recorded, and staff should not be flooded with off-topic messages.
- **Decision:** A request for a person, or an answer rejected twice, opens a case in an `escalations` table. The inbox saves it before the user is told. A partial unique index allows one unfinished case per user. If nothing was found, a person is only offered, at most once in 24 hours. Staff list, read, answer and close cases through HTTP endpoints with a shared key; without a configured key the endpoints don't exist. An answer is claimed with one atomic update (`open -> sending -> resolved`). If it is unknown whether it arrived, the case stays `sending` and is not sent again.
- **Alternatives:** LangGraph's `interrupt` with a checkpointer; a case for every unanswered question; copying the conversation into the case; muting the bot during a case; a web page or Telegram commands for staff.
- **Consequences:** staff are not notified and must look at the list. One shared key cannot tell staff members apart. A case with an unknown outcome needs a person to close it. Phone numbers and chat IDs are not shown to staff.

## ADR-014: Short-term memory with two merged searches, and deletion after 30 days (2026-12-28)
- **Context:** Follow-ups such as "And on Sunday?" were searched and answered without their subject. The free quota allows 500 chat calls and 1,000 embedded texts a day. Messages were never deleted.
- **Decision:** For each message, load the same user's last three answered questions from the last 30 minutes. Search twice, with the message alone and with the last two questions in front, and merge the best two of each. Show the conversation to the model, but accept only document quotes as evidence. Delete messages after 30 days, except the conversations of unfinished cases.
- **Measured (small, self-written sets):** message alone 3 of 5 follow-ups; joined text 5 of 5, but only 47 of 56 changes of topic; both merged 5 of 5 and 56 of 56. With one previous question 3 of 6 longer chains, with two 6 of 6.
- **Alternatives:** rewriting the question with an LLM; LangGraph's checkpointer as memory; the whole history; persistent user profiles.
- **Consequences:** no extra chat call, but two embedded texts per question with context, which just fits the daily quota. Chains of several follow-ups without a subject can still fail.

## ADR-015: Measure the search on labelled questions before changing it (2026-12-28)
- **Context:** Hybrid search is planned, but nothing showed where vector search fails. Five documents with 18 chunks were too easy a test.
- **Decision:** Extend the fictional documents to 12 (69 chunks) with confusable codes, forms and fees. Label 44 questions of six types with the exact evidence text, written before the first measurement. Score the bot's own search with Hit@K, Recall@K and MRR, per type and with counts. Half of the questions (`--final`) stays unused until vector, full-text and hybrid search are compared in 3.3. The command refuses to run if the database differs from the documents. Keep exact search and set no limit on the similarity score.
- **Measured (19 answerable development questions):** at least one piece of evidence in the first three chunks for 17, in the first five for 19; Recall@3 0.87. Unanswerable questions score 0.648-0.716 and answerable ones from 0.608, so a limit that refuses the former also refuses 8 of 19. Exact search takes about 5 ms.
- **Alternatives:** judging only final answers; labelling chunk numbers, which change with the chunk size; an evaluation framework; an HNSW index.
- **Consequences:** few questions, all by one author: only large differences are meaningful (one question is 5 percentage points). Editing a document can invalidate a label, which a test reports. The chunks are not changed here, so that each change can be measured alone.

## ADR-016: Full-text search in PostgreSQL, any word matches, codes as one word (2026-12-28)
- **Context:** Vector search confuses look-alike courses. PostgreSQL's full-text search is already available, but it requires every word by default and reads `EC-302` as "ec" and the number -302, so "EC 302" and "EC302" don't match.
- **Decision:** A generated `tsvector` column with a GIN index, filled by PostgreSQL. Codes of up to three letters and three digits are joined (`EC302`) in the column and in the question. A chunk matches if it has any word of the question, ranked by `ts_rank`. User text goes only through `plainto_tsquery`, which knows no operators. The bot doesn't use this search until 3.3 has compared it (result: ADR-017).
- **Measured (19 answerable development questions):** evidence in the first three: all words required 5, any word 15, all words first and then any 15; vector search 17. Full-text search finds both questions that vector search misses, and vector search finds all four that full-text search misses.
- **Alternatives:** Elasticsearch or a BM25 extension; a trigram index for typing errors; filling the column in Python.
- **Consequences:** no quota and no new embeddings. `ts_rank` doesn't weigh rare words more, which costs one question. English only, and document titles are not searched. With 69 chunks PostgreSQL reads all of them instead of using the index.

## ADR-017: Keep vector search; hybrid search was not better (2026-12-28)
- **Status:** replaced by ADR-021 for questions without earlier messages.
- **Context:** On the development questions vector and full-text search missed different ones, so a fusion looked promising. It adds a second query and a component that must be explained and maintained.
- **Decision:** Fuse the first ten of each search with Reciprocal Rank Fusion. Three variants were fixed in advance; the development half chose constant 60 with vector search weighted double. The rule was fixed before the held-back half was opened: the bot switches only with a higher Recall@3 and no lower Hit@3. The rule was not met, so the bot keeps vector search. The hybrid code stays for later measurements.
- **Measured (19 answerable questions per half):** Recall@3 on the development half: vector 0.87, full-text 0.71, hybrid 0.89 (0.82 with equal weights). On the held-back half: vector 1.00, full-text 0.71, hybrid 0.97. Over all 38, vector and hybrid tie at 0.934, with two questions won by each. Hybrid takes 6.4 ms instead of 4.6 ms and no extra quota.
- **Alternatives:** switching because hybrid search is common practice; tuning further after seeing the result; a reranker; BM25 for a better keyword ranking.
- **Consequences:** "What is the prerequisite for EC-302?" stays unanswered. The held-back questions are used up. Vector search was already perfect on them, so they could show harm but no gain. To be decided again with more documents or real questions, on new test questions.

## ADR-018: Grade replies by rules, behaviour first (2026-12-28)
- **Context:** Phase 3 measured only the search. Users see the reply, which also depends on the model, the answer check and the routing, and can differ from run to run. The free quota allows 500 chat calls a day.
- **Decision:** 80 new questions of ten types, checked by a person before the first run and then frozen. Each states the right behaviour (answer, refuse, pass to a person), the required facts as patterns, known wrong facts and the evidence. The bot's real workflow answers them; code grades the behaviour first, then the facts after normalising numbers, times and dates. Every reply is saved, so runs can be continued and read. Half of the questions stays unused until the searches are compared.
- **Measured (development half, 40 questions, two runs):** 38 correct in both, no false answers (8 questions), no false refusals (25). Median 1.6 s, but 6 of 78 replies took over 30 s.
- **Alternatives:** comparing with a model answer word by word or by embedding similarity; an LLM judge for everything; an evaluation framework.
- **Consequences:** grading is free, repeatable and explainable, but blind to a wrong conclusion drawn from right facts: one such reply was graded correct. Our own quote check is not reported as groundedness, because the bot would be grading itself. Both need an independent judge (4.2). Few questions by one author: the 95% interval is about 83-99%.

## ADR-019: An LLM judge from another provider, checked against a person (2026-12-28)
- **Context:** Rules can't see a wrong conclusion or a dropped condition. A judge that agrees with everything would look good, because nearly all of the bot's replies are good.
- **Decision:** `openai/gpt-oss-120b` at Groq answers three yes/no questions about each saved reply (grounded, correct, complete) and states the problem before the verdict, as strict JSON. A person first graded 40 replies without being told which 20 were broken on purpose. 20 were for improving the prompt, 20 for the result, with a rule fixed in advance: at most 2 of about 10 bad replies missed, at most 1 false alarm. It is used for evaluation only.
- **Measured (test half):** 10 of 10 bad replies caught, 1 false alarm in 10, kappa 0.90, identical in a second run. The rules of 4.1 caught 4 of 10. The judge found nothing wrong with 36 of the bot's 38 different answers.
- **Alternatives:** a Gemini model as judge (shares the provider and possibly the blind spots); an evaluation framework; an entailment model; a judge in the live bot (a call and a delay per message).
- **Consequences:** a second key, needed only for this evaluation, and college text goes to a second provider, so made-up data only. Few replies, one person and self-made errors: the interval for 10 of 10 is about 72-100%. All three false alarms (both halves) are replies broken on purpose that the person had marked as fine; the grades were not changed afterwards. Single criteria agree less (kappa 0.57 to 0.83), so only the overall verdict is relied on. A changed prompt must be measured again; a test enforces it.

## ADR-020: Five passages instead of three, decided by rules, judge and person (2026-12-29)
- **Context:** The bot failed where the needed passage was in fourth place. A better prompt was tried first (two added lines, alone and together): on 12 practice questions the rules found all four versions right, so the prompt was kept, and the failures on the 12 check questions were failures of the search.
- **Decision:** The model gets the five best passages. Chunks, embeddings and the search itself stay the same. The rule was fixed before measuring five passages: fewer wrong replies, no false answers, no more false refusals than before, at least 38 of 40 development questions correct in both runs, at most 60% more tokens. Groq's judge would have needed more than a day (100 calls a day), so the same model at Cloudflare flagged suspicious replies. It had not passed the test of 4.2 (2 false alarms, 1 allowed), so it doesn't decide: a person graded all flagged replies mixed with ten unflagged ones, without knowing which were which. This change was fixed before that judge saw the replies.
- **Measured (64 questions, two runs):** something wrong with 10 of 128 replies with three passages and 6 with five; false refusals 2 and 0; 40% more tokens. The person corrected three of their 16 grades, two of them after seeing the result: 10 against 7 as first graded, 10 against 8 after the first correction.
- **Alternatives:** three passages with a new prompt; more or larger chunks; a reranker; hybrid search (ADR-017); waiting for Groq.
- **Consequences:** a close result. The gain is on the 24 new questions (7 to 1), not on the 40 development questions (3 to 5). The bot now misses less but can mix up look-alike courses in vague questions, which sounds certain and is worse than "not found". Pressing "more passages" on the grading screen shows how many there are, so the person was not perfectly blind. The held-back questions in 4.3 are the test; going back means changing one number. Follow-ups still use two passages from each of two searches. The judge was run on the replies of the other prompts only after this decision: the line about conditions (prompt A) repaired a dropped limit in one question. That is one question, so it is noted for a later test and not used now.

## ADR-021: Hybrid search for questions on their own, by a rule fixed in advance (2026-12-30)
- **Context:** ADR-017 compared passages, on questions where vector search was already perfect. What counts is the reply. 40 questions had been held back for this.
- **Decision:** Vector, hybrid and full-text search with five passages and vector search with three answered the same 40 questions twice, taking turns. Rules, an LLM judge that flags, and a person who decides without knowing the version graded the replies. Rule fixed before the first question: fewer wrong replies in both runs, at least three fewer in total, no more false answers or refusals. Hybrid search met it, so `Retriever` uses it. Follow-ups keep two vector searches, because the test contained none and hybrid search was worse in a separate check.
- **Measured:** wrong replies of 80: vector 6, hybrid 2, full-text 8, vector with three passages 6. Recall 1.00, 1.00, 0.92, 0.98. Hybrid against vector: better on two questions, worse on none, p = 0.50. Changes of topic, best two of each search: vector 56 of 56, hybrid 50 of 56. Details: [EVALUATION.md](EVALUATION.md).
- **Alternatives:** keeping vector search because the evidence is weak, which would mean ignoring the rule after seeing the result; hybrid search for follow-ups too; repairing the check first, which would have used the held-back questions for tuning.
- **Consequences:** the win isn't a win of the search. Both found all the evidence; on two questions the quote check rejected correct answers, because the model named the overlapping neighbour of the passage it had copied from. Hybrid search makes that rarer by chance of order. With the judge's verdicts instead of the person's, the rule would not have been met (4 against 6). The scores of the two searches differ in scale (fused at most 0.05), so logs name the search. Going back is one argument (`hybrid=False`). The check should be repaired next, and both searches compared again on new questions: the held-back ones are used up.

## ADR-022: A quote may be cut by the border of a chunk (2026-12-30)
- **Context:** The comparison of the searches showed that the check of ADR-012 rejects correct answers. Chunks repeat the last 20 words of the one before, so the model sees some sentences twice, once cut. It copies the complete one and sometimes names the passage with the cut one.
- **Decision:** If a quote isn't in the source it names, the check joins that passage with its direct neighbours, if the model was given them, and looks again. The quote must touch the named passage. The passage that really holds the quote is stored as evidence.
- **Measured:** all 32 recorded replies to the two affected questions pass; 21 were rejected before. Every sentence of the 12 documents was tried under the name of every chunk (22,011 pairs): besides the 517 that stand in the named chunk, 103 pass, and all of them are cut at its border. Development questions, one run: 39 of 40 correct, no false answers, no false refusals, no second attempts.
- **Alternatives:** accepting a quote from any passage the model was given. This was the first plan, but look-alike documents hold sentences such as "The course carries 4 credits and is taught by Dr. ...", which are real and about another course. Also: chunks that end at sentences, which changes all chunks and measurements; another prompt.
- **Consequences:** a sentence that the model credits to a passage it doesn't touch is still rejected, even if it is right. The results of ADR-021 were measured with the old check.

## ADR-023: Three limits, counted in PostgreSQL (2026-12-30)
- **Context:** Anyone can find the Telegram bot, and all users share 500 free chat calls a day. One person could use them up within an hour, or flood the bot.
- **Decision:** 10 messages in 60 seconds and 50 questions in 24 hours per user, 450 chat calls in 24 hours for the whole bot, all configurable. A sliding window log: the messages are saved anyway, so the limiter counts rows. Whoever reaches a limit is told once a flood, or at most once an hour for the daily limits; the rest is silence. Greetings and requests for a person still work after a daily limit. If counting fails, the message is answered. Wrong staff keys lock nobody out.
- **Measured:** about 5 ms per message with 34,000 stored messages. Real use so far: at most 4 messages a minute and 26 a day by one Telegram user.
- **Alternatives:** Redis with a token bucket (another service, for a load that doesn't exist); a fixed window (allows twice the limit around the full minute); counting in memory (forgets everything at a restart); a limit in tokens (every call already has a bounded size); a lockout for the staff key (the key is random and can't be guessed, and anybody could lock the staff out).
- **Consequences:** many accounts together can still reach the bot's limit; it then refuses questions but causes no errors or costs. Messages processed at the same moment can pass a daily limit by a few, which is what the 50 calls in reserve are for. Failed calls and evaluation runs aren't counted. Unsigned requests are refused, but limiting them is the job of a proxy (Phase 7).

## ADR-024: Against prompt injection, check what the answer may say (2026-12-30)
- **Context:** Prompt injection can't be prevented reliably. The bot's model has no tools, so a hijacked one can only return text. But the check of ADR-012 accepted any sentence without new numbers, as long as one true quote came with it.
- **Decision:** Three more checks in code. Links, addresses, @names and long numbers must be in a quote, even if the question contains them. Every sentence needs a word of the evidence, and half of its words must be in the evidence or the question. Invisible characters are removed from messages and documents. In addition, `scripts.ingest` refuses documents with hidden text and stops at sentences that speak to an AI or contain a contact, until it is run with `--reviewed`. The prompt stays as it was: the development attacks left no room to show an improvement.
- **Measured (held-back attacks, two runs each):** reached the user 8 of 40 before, 3 of 40 after; the model obeyed 8 times in both. Honest look-alikes 20 of 20 in both, development questions 39 and 38 of 40 (the lost one was not touched by the new checks). The rule was fixed in advance and is met. Ten attacks written knowing the checks: 8 of 20 reached the user.
- **Alternatives:** blocking phrases such as "ignore previous instructions" (easy to reword, and it hits honest questions); a second model as a guard (doubles the calls, can be injected itself); sending the quotes instead of an answer (safest, but no longer an answer to the question); keeping the system prompt secret (it holds no secret).
- **Consequences:** an attack that is stopped costs a second call, and if that fails too, the case goes to staff. A false sentence in a document that sounds like a rule is still believed; only people can control that. The word rule knows English endings and shared words, so an answer wholly in Hindi script would be rejected. The attacks, the patterns that recognise success and the checks have one author.

## ADR-025: On request, erase the text at once and delete the rows a day later (2026-12-30)
- **Context:** Users must be able to delete their data; Telegram's terms require it. But the limits of ADR-023 count stored messages, so a plain `DELETE` would reset them: ask 50 questions, delete, ask again, until everyone's quota is gone.
- **Decision:** `/delete` asks for a confirmation. Then one transaction deletes the user's cases and all messages older than 24 hours, and empties the newer ones (new column `erased_at`): text, reply, raw answer, quotes and sources go; sender, times, kind and number of calls stay. The clean-up job, now hourly instead of daily, deletes the emptied rows after 24 hours, which is as far back as the limits look. Rules recognise the request and the confirmation; the model has no part in it. The bot says "Done" only after the transaction.
- **Alternatives:** a plain `DELETE` (gets around the limits, and a repeated delivery would be answered again); a separate table of counters (a second way of counting that can disagree with the first, and it needs the user ID as well); a hash instead of the user ID (chat IDs are few enough to try them all, so it would only look anonymous); keeping cases for the staff (then "deleted" isn't true); a deletion by the staff on request (slow, and nobody may be there); no confirmation (it can't be undone).
- **Also:** PostgreSQL logs neither rows nor statements of failed queries any more (`log_error_verbosity=terse`, `log_min_error_statement=panic`), and SQLAlchemy's errors hide the values.
- **Consequences:** for up to about 25 hours it is still stored that a user wrote. Bugs in SQL are harder to find from the database log. Old bytes can stay in PostgreSQL's files for a while. A user can delete an open request to the staff, and also evidence of abuse.

## ADR-026: Repeat calls to Gemini ourselves, within 20 seconds in total (2026-12-30)
- **Context:** Phase 6 allows improvements only for a measured need. 8% of 674 saved replies took over 10 s, most of them 32-33 s. The SDK sleeps as long as the header `Retry-After` says for chat calls, without a limit, ignoring its own `max_delay`, and logs nothing.
- **Decision:** The SDK's retries are off. `Gemini._call` makes up to four attempts, with waits of 1, 2 and 4 s plus a random part, an attempt has at most 10 s, and all of them together 20 s. An overload (503) is asked again soon, whatever the header says. A quota (429) is waited for as long as Google says, or given up at once if that is too long. Every failed attempt is logged with code and waiting time, without its message.
- **Measured:** every overload in the runs was a 503 with `Retry-After: 30`. With three attempts, 4 of 5 affected questions were rescued; with four attempts, 114 questions: no reply took over 20.5 s, but 4 of 114 questions (3.5%) ended in "cannot answer", so the 2% limit was not met. In these four, an attempt got no response or a very late 503, which left no time for another. So each attempt got its own limit of 10 s (7 of 845 good answers took longer). Measured again with 114 questions: none without an answer, longest reply 7.0 s, 38 of 40 correct in all three runs, 7 of 7 overloads bridged. No attempt hung in these runs, so the benefit of the 10 s is shown by tests only.
- **Alternatives:** `max_delay` in the SDK (has no effect here); no retries (each overload would reach the user); a retry library (the total time and the quota rule would still be ours); a second model during overload (needs its own quality test); a second request in parallel (doubles the use of a small quota).
- **Not added, for lack of a need:** a reranker (of 59 questions with known evidence, a passage was missing in 3, two of them vague ones that may be refused); Langfuse (the log and the `answers` table already show steps, times, tokens and passages); DeepEval or promptfoo (retrieval, replies, a judge and attacks are already measured by own programs).
- **Consequences:** ignoring the header adds some load to a busy service; four attempts limit that. An attempt that takes over 10 s is cut off, even if a good answer was coming. A longer outage still ends in "cannot answer". The loop must be checked again when the SDK is updated.

## ADR-027: The bot in a container, started by one command (2026-12-31)
- **Context:** Only the database ran in Docker. The bot needed Python, its packages, a migration and the right order, all by hand.
- **Decision:** One image for two services. `migrate` brings the tables up to date and ends; `app` starts only if that worked, and is healthy when `/ready` reaches the database. The base image is pinned by its digest. The process isn't root, the file system is read-only, all extra rights are dropped. `.dockerignore` lists what may come in, instead of what must stay out. Only the settings the bot reads are passed on, so the keys of the judges stay outside. The container restarts after a crash, but not with Docker.
- **Also:** a restart takes seconds, but a message being answered stays claimed for five minutes, and abandoned ones were looked for only at startup. So the last question before a restart could wait until the next one. Now the bot looks every minute. Passed readiness checks are logged only at level DEBUG.
- **Alternatives:** Alpine (smaller, but another C library, for which packages may have to be compiled); migrations when the bot starts (several copies would run them at once, and errors are harder to see); loading documents automatically (uses quota, and a person must read the warnings); `restart: unless-stopped` (the bot would start with Docker and use quota unnoticed); several processes (each would poll Telegram, which allows one).
- **Consequences:** `docker compose up` now starts the bot too; `up db` starts only the database. New documents need a new image. The bot can't run in several copies yet. It still stops with the computer.
