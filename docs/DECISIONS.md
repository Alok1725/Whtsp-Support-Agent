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
