# Glossary

Short definitions of terms used so far (Phase 0). The number shows where each is explained in full.

| Term | Meaning |
|---|---|
| Abstention | The system says it can't answer instead of guessing (0.4) |
| Backoff and jitter | Waiting longer after each failed attempt, plus a random amount (0.1) |
| Bi-encoder | Embeds the question and passage separately, then compares the vectors (0.3) |
| Chunk | A passage that is embedded and retrieved as one unit (0.3) |
| Context window | The most tokens a model can handle in one call (0.1) |
| Cosine similarity | How closely two vectors point the same way, from −1 to 1 (0.2) |
| Cross-encoder | Reads the question and passage together; accurate but slow; used for reranking (0.3) |
| Dense retrieval | Search by comparing embedding vectors (0.3) |
| Dependency injection | Passing in what a function needs, so tests can supply a fake (0.1) |
| Embedding | A list of numbers representing a text's meaning (0.2) |
| Exact k-NN | Comparing with every vector to find the K nearest; also called brute force (0.3) |
| False abstention | Saying "not found" when the documents do contain the answer (0.4) |
| Grounded / faithful | Supported by the retrieved text; not necessarily true (0.4) |
| Hallucination | A fluent answer that isn't supported by any evidence (0.1, 0.4) |
| hit@K | Whether the evidence appears in the top K results (0.3) |
| Hybrid search | Combining dense and lexical search (planned, Phase 3) |
| Lexical search | Matching exact words, as in full-text search (0.2) |
| Matryoshka embedding | An embedding whose first N numbers still work as a smaller embedding (0.2) |
| Naive RAG | Chunk, embed, retrieve the top K once, generate once (0.3) |
| Overlap | Words repeated between neighbouring chunks (0.3) |
| Prompt injection | Text that tries to make the model ignore its instructions (0.3) |
| Pure function | Same input gives the same output, with no side effects; easy to test (0.1) |
| RAG | Retrieval-Augmented Generation: put retrieved passages in the prompt (0.3) |
| System instruction | The developer's rules for the model; not a security boundary (0.1) |
| TDD | Test-driven development: failing test, then code, then refactor (0.1) |
| Token | A piece of a word; the unit of billing and limits (0.1) |
| Top-K | The K highest-scoring results (0.3) |
