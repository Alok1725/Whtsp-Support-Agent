# CODE_FLOW: Single Reference for How the Whole System Runs

_Living document, updated every milestone. Last updated: 2026-12-26 (covers Milestones 0.0–0.4)._
_Every trace below was checked against our code and the installed library source (`google-genai` 3.12.0, `python-dotenv` 1.2.4)._

---

## 0. How to read the traces

```
[3] caller_function(args)                         file.py
 │    data: what goes in
 ├─[4] callee(args)                                file.py
 │     └─► returns X  (type/shape)  ── back to [3]
 └─► [3] continues with X, then calls the next step
```

- `[n]` is the step number in execution order. Indentation means "called from the line above".
- `└─► returns` shows what comes **back** and who receives it.
- **Cost** gives Big-O (n = number of texts, L = text length, d = dimensions, N = corpus size), plus practical cost: network calls, latency, tokens and quota.

---

## 1. What kind of system this is (technique identity)

| Stage | What exists | Precise technique name |
|---|---|---|
| 0.1–0.2 | An LLM caller and an embedding and similarity toolkit. No RAG yet, only its two building blocks: a *generator* (LLM) and a *dense retriever primitive* (embeddings + cosine). | LLM inference over an HTTP API; **bi-encoder dense embeddings** (each text encoded independently), Matryoshka-truncated to 768 dimensions, compared with cosine similarity on unit vectors |
| **0.3–0.4 (now)** | Documents → chunks → embeddings → top-K → prompt → answer | **Naive (vanilla) RAG**, also called retrieve-then-generate: dense retrieval only, **exact brute-force k-NN** in NumPy, fixed-size chunking with overlap (80 words / 20), **single-shot** (one retrieval, one generation), top-K chunks placed into the prompt |
| Phase 1 | The same pipeline behind a FastAPI webhook, with vectors in PostgreSQL + pgvector | Naive RAG served as an API, with a database-backed vector store |
| Phase 2 | LangGraph workflow: validate → classify → retrieve → generate → validate grounding → answer **or** escalate | **Workflow-orchestrated ("agentic") RAG with grounding validation and human-in-the-loop fallback**. "Agentic" here means a stateful graph with conditional routing, *not* an autonomous agent choosing its own tools. |
| Phase 3 | Vector search + PostgreSQL full-text search, fused | **Hybrid RAG**: dense (pgvector) + lexical/sparse (PostgreSQL `tsvector`/`ts_rank`) retrieval, fused with **Reciprocal Rank Fusion** |
| Phase 6 (only if measured need) | Re-score the top candidates | **Retrieve-and-rerank** with a cross-encoder |

**Final system, in one sentence:** *a hybrid-retrieval (dense + lexical, RRF-fused) RAG system, orchestrated as a stateful LangGraph workflow, that validates answer grounding and escalates unsupported questions to a human through a persisted escalation record.*

**What it is not:** not fine-tuning (the model's weights never change), not GraphRAG (no knowledge graph), and not long-context stuffing (we send only the retrieved chunks).

---

## 2. Setup and runtime layers: what happens before our code runs

```
PowerShell:  .\.venv\Scripts\python.exe -m phase0.llm_call "question"
   │
   ├─ 1. Windows starts the venv's python.exe → sys.prefix = ...\.venv
   │      → imports resolve from .venv\Lib\site-packages (our pinned packages)
   ├─ 2. "-m": Python puts the CURRENT DIRECTORY at sys.path[0]
   │      → `import phase0` works only when run from the project root
   ├─ 3. Imports package `phase0` → runs phase0/__init__.py (docstring only)
   ├─ 4. Runs phase0/llm_call.py as module "__main__":
   │      top-level code executes: imports (google.genai is the heavy one),
   │      constants, RETRY_OPTIONS object built, functions/dataclass defined
   └─ 5. Reaches `if __name__ == "__main__": sys.exit(main(sys.argv[1:]))`
          → our code starts at main()
```

**Configuration chain** (how the API key reaches the SDK):

```
.env file ──load_dotenv()──► os.environ ──load_gemini_settings()──► GeminiSettings ──create_client()──► genai.Client
            (finds .env: starts in the        (validates, strips,           (frozen dataclass,     (holds key, sends it as
             caller file's folder and          raises ConfigError)           key hidden from repr)   x-goog-api-key header)
             walks UP the parent folders;
             existing env vars win)
```

**Test chain:** `python -m pytest` → reads `pyproject.toml` (`testpaths`, `pythonpath=["."]`, `addopts -m "not live and not eval"`, markers) → collects `tests/**/test_*.py` by **importing** them (so a missing module fails at *collection*) → filters by marker → runs each `test_*` function, injecting fixtures such as `tmp_path` → reports.

---

## 3. Module map and dependency graph

```
                    ┌──────────────────────────── ENTRY POINTS ─────────────────────────────┐
                    │  phase0/llm_call.py (main)        phase0/embeddings_demo.py (main)    │
                    └──────────┬─────────────────────────────┬───────────────┬─────────────┘
                               │                             │ imports       │
                               │            create_client ◄──┘ (from llm_call)│
                               ▼                                             ▼
   CONFIG LAYER        phase0/config.py  ◄──────────────────────────  (both use it)
                       load_gemini_settings, GeminiSettings, ConfigError

   DOMAIN LOGIC        phase0/embeddings.py                 phase0/similarity.py
   (our code)          format_*, EmbeddingCache,            cosine (python / numpy),
                       embed_texts, _request_embeddings      matrix, jaccard
                               │                              (pure NumPy, no I/O)
                               ▼
   PROVIDER / SDK      google.genai  ── client.interactions.create   → POST /v1/interactions
   LAYER                              ── client.models.embed_content → POST /v1/models/{model}:batchEmbedContents
                               │       (HTTP via httpx; retries via tenacity for models.*)
                               ▼
                                                              (0.3 modules: see the second diagram)
   EXTERNAL            Google Gemini API (generativelanguage.googleapis.com)
```

**RAG modules added in 0.3** (each arrow means "imports"):

```
rag.py ──► documents.py                     load files
   │  ├──► chunking.py ──► documents.py      split into chunks
   │  ├──► retrieval.py ──► chunking.py      index, rank, retrieve
   │  │        └─────────► embeddings.py    vectors + cache
   │  ├──► llm_call.py                      build_request, generate, create_client
   │  └──► config.py                        settings
   ▲
chunking_experiment.py                      reuses everything except the chat call
limitations.py                              reuses everything; adds diagnose()
```

**Rules this structure follows:**
- **Arrows point one way:** entry points → domain logic → SDK. `similarity.py` imports nothing of ours, so it can never cause a circular import.
- **Pure functions are kept apart from I/O:** `build_request`, `parse_interaction`, `format_*`, everything in `similarity.py`, and `_key` are pure, so they're unit-tested without a network.
- **Dependency injection:** `embed_texts(client, ...)` receives its client instead of creating one. Tests pass a fake client, which works because Python duck typing only needs a `.models.embed_content` attribute.
- **Known coupling (to fix in Phase 1):** `embeddings_demo` imports `create_client` from `llm_call`, which runs `llm_call`'s top-level code too. In Phase 1, client creation moves into a dedicated provider module.

---

## 4. Entry point A: `python -m phase0.llm_call "question"` (Milestone 0.1)

```
[1] main(argv=["What is a token ...?"])                                    phase0/llm_call.py
 │
 ├─[2] load_dotenv()                                                       python-dotenv
 │     reads .env → sets missing os.environ keys
 │     └─► returns True (found)                                    ── back to [1]
 │
 ├─[3] load_gemini_settings(os.environ)                                    phase0/config.py
 │   ├─[3a] _require(env, "GEMINI_API_KEY")   → env.get(...).strip() → "<the key string>"
 │   ├─[3b] _require(env, "GEMINI_CHAT_MODEL") → "gemini-3.5-flash-lite"
 │   ├─[3c] _require(env, "GEMINI_EMBEDDING_MODEL") → "gemini-embedding-2"
 │   │      (any missing/blank → raise ConfigError("... GEMINI_X is missing ..."))
 │   └─► returns GeminiSettings(api_key=<hidden>, chat_model=..., embedding_model=...)
 │       ── back to [1].  If ConfigError: [1] prints to stderr, returns 1 → exit code 1
 │
 ├─[4] question = " ".join(argv) or DEFAULT_QUESTION
 │
 ├─[5] build_request(question, settings, system_instruction=DEFAULT_SYSTEM_INSTRUCTION)
 │     validates non-empty, max_output_tokens > 0  (else raise ValueError)
 │     └─► returns dict:
 │         {"model": "gemini-3.5-flash-lite", "system_instruction": "...", "input": "...",
 │          "generation_config": {"max_output_tokens": 300, "thinking_level": "low"},
 │          "store": False}                                          ── back to [1]
 │
 ├─[6] create_client(settings)
 │     genai.Client(api_key=..., http_options=HttpOptions(timeout=30000 ms,
 │                                                        retry_options=RETRY_OPTIONS))
 │     (no network yet: just builds the client object)
 │     └─► returns genai.Client                                     ── back to [1]
 │
 ├─[7] generate(client, request)                                           ── NON-STREAMING
 │   ├─ started = perf_counter()
 │   ├─[7a] client.interactions.create(**request)                          google/genai/_gaos/interactions.py
 │   │     SDK: serializes dict → JSON
 │   │          POST https://generativelanguage.googleapis.com/v1/interactions
 │   │          header x-goog-api-key: <key>   (HTTP client: httpx)
 │   │          on 429/5xx: wait ~1s, 2s, 4s (+ jitter), up to 4 attempts
 │   │     Google: auth → rate-limit check → tokenize → prefill → decode loop
 │   │     SDK: parses JSON → Interaction object
 │   │     └─► returns Interaction(.output_text, .usage, .status, .steps) ── back to [7]
 │   ├─[7b] parse_interaction(interaction, latency_seconds=1.86)
 │   │     ├─ _count(usage, "total_input_tokens")  → 44   (None → 0)
 │   │     ├─ _count(usage, "total_output_tokens") → 63
 │   │     ├─ _count(usage, "total_thought_tokens") → 0
 │   │     ├─ _count(usage, "total_tokens")         → 107
 │   │     └─► returns LLMResult(text, 44, 63, 0, 107, 1.86)       ── back to [7]
 │   └─► returns LLMResult                                          ── back to [1]
 │
 ├─[8] _print_result("Non-streaming", result)  → prints text + token line
 │
 ├─[9] for fragment in stream(client, request):                           ── STREAMING
 │     │  Calling stream(...) does NOT run it: it returns a GENERATOR object.
 │     │  Each loop iteration calls next() on it:
 │     │
 │     │  first next() → generator body starts:
 │     │   ├─[9a] client.interactions.create(**request, stream=True)
 │     │   │     same POST, but the response is a stream of server-sent events
 │     │   │     └─► returns Stream (an iterator of events)
 │     │   └─ for event in Stream:
 │     │        if event.event_type == "step.delta" and event.delta.type == "text":
 │     │            yield event.delta.text   ──► PAUSES generator, hands the text to [9]
 │     │
 │     │  [9] prints fragment + "|", records time of first fragment,
 │     │      calls next() again → generator RESUMES right after its `yield`
 │     │  ... repeats (ping-pong) ...
 │     │  Stream ends → generator body finishes → StopIteration → for-loop exits
 │
 ├─[10] prints "[timing] first fragment after 1.42s, done after 1.74s"
 └─► main returns 0 → sys.exit(0) → process exit code 0
```

**Cost by stage**

| Step | Big-O | Practical cost (measured 2026-12-20) |
|---|---|---|
| Imports (before [1]) | — | Most of the ~1s start-up (google.genai is large) |
| [2] load_dotenv | O(file size + folder depth) | microseconds |
| [3] settings | O(total length of values) | microseconds |
| [5] build_request | O(question length) for `strip()` | microseconds |
| [6] create_client | O(1) | no network |
| **[7a] interactions.create** | Server: prefill over n_in tokens, then n_out sequential decode steps | **1 request, 1.86s, 44 input + 63 output tokens.** Uses 1 of 500 daily chat requests. |
| [7b] parse | O(1) | microseconds |
| [9] streaming | Client: O(number of events) | 1 more request. First text after 1.42s, done after 1.74s. |

**Why latency grows with output length:** prefill processes all input tokens in parallel (one big pass). Decoding is **sequential**, one forward pass per output token. So latency ≈ time to first token + n_out × time per token. That's why `max_output_tokens` caps both cost and latency.

---

## 5. Entry point B: `python -m phase0.embeddings_demo` (Milestone 0.2)

```
[1] main()                                                              phase0/embeddings_demo.py
 ├─[2] load_dotenv()  → True
 ├─[3] load_gemini_settings(os.environ) → GeminiSettings           (same as A[3])
 │
 ├─[4] names = list(SENTENCES)                        → list[str], 8 keys
 │     texts = [format_for_similarity(s) ...]         phase0/embeddings.py
 │          each → "task: sentence similarity | query: <sentence>"
 │     └─► texts: list[str], 8 items
 │
 ├─[5] create_client(settings) → genai.Client                     (imported from llm_call)
 ├─[6] EmbeddingCache(Path(".cache/embeddings.json"))
 │     __init__: file exists? → json.loads(read_text()) → dict[sha256-hex → list[float] (768)]
 │                     else  → {}
 │
 ├─[7] embed_texts(client, texts, model="gemini-embedding-2", dimensions=768, cache)
 │   ├─[7a] reject any blank text → ValueError
 │   ├─[7b] missing = de-duplicated [t for t in texts if cache.get(model, 768, t) is None]
 │   │       cache.get → _key(): sha256(f"{model}|{dims}|{text}").hexdigest() → dict.get()
 │   │       FIRST RUN: missing = all 8          CACHED RUN: missing = []  (skip to [7d])
 │   │
 │   ├─[7c] for each batch of ≤20 in missing:            (8 texts → 1 batch)
 │   │   ├─ _request_embeddings(client, batch, model, dims)
 │   │   │   ├─ contents = [types.Content(parts=[types.Part.from_text(text=t)]) for t in batch]
 │   │   │   │     (ONE Content per text; a plain list[str] would be AGGREGATED into 1 vector)
 │   │   │   ├─ client.models.embed_content(model, contents,
 │   │   │   │       config=EmbedContentConfig(output_dimensionality=768))   google/genai/models.py
 │   │   │   │     SDK (Gemini API path): POST /v1/models/gemini-embedding-2:batchEmbedContents
 │   │   │   │     retries: tenacity, exponential backoff with jitter
 │   │   │   │     └─► returns EmbedContentResponse(.embeddings: list[ContentEmbedding(.values)])
 │   │   │   ├─ vectors = [list(e.values) for e in response.embeddings]  → 8 × list[float](768)
 │   │   │   ├─ len(vectors) != len(batch)? → raise EmbeddingError   (aggregation guard)
 │   │   │   └─► returns vectors                                     ── back to [7c]
 │   │   ├─ cache.put(model, 768, text, vector) for each (text, vector)
 │   │   └─ cache.save() → json.dumps → write file     (after EVERY batch)
 │   │
 │   └─[7d] return np.array([cache.get(model, 768, t) for t in texts])
 │          └─► np.ndarray shape (8, 768), float64, rows in the ORIGINAL order  ── back to [1]
 │
 ├─[8] prints shape, vector norms (all 1.0000 → normalized), first 5 values
 │
 ├─[9] cosine_similarity_matrix(vectors)                              phase0/similarity.py
 │   ├─ norms = np.linalg.norm(V, axis=1, keepdims=True)     → shape (8, 1)
 │   ├─ any norm == 0 → raise ValueError
 │   ├─ U = V / norms          (broadcasting: each row divided by its norm) → (8, 768)
 │   └─► returns U @ U.T       → (8, 8), S[i][j] = cos(θ_ij)              ── back to [1]
 │
 ├─[10] for each chosen pair: jaccard_similarity(a, b)
 │        regex \w+(?:-\w+)* → word sets → |A∩B| / |A∪B|  → float   ("CS-301" stays one word)
 │
 ├─[11] off-diagonal range via boolean mask ~np.eye(8)
 └─► returns 0
```

**Cost by stage**

| Step | Big-O | Practical cost |
|---|---|---|
| [6] load cache | O(file size) | 83,648 bytes for 8 vectors (JSON text, about 10.4 KB per vector) |
| [7b] cache lookups | O(n·L): SHA-256 per text, O(1) dictionary lookup | microseconds |
| **[7c] API** | ⌈m/20⌉ HTTP requests for m missing texts | First run: **1 HTTP request, but 8 counted against quota.** The quota counts **each text** (dashboard showed 10 after 8 + 2 texts). Cached run: **0**. |
| [7d] build the array | O(n·d) | 8 × 768 numbers |
| [9] similarity matrix | **O(n²·d)**: 64 × 768 ≈ 49K multiply-adds | microseconds |
| [10] Jaccard | O(L) per pair | microseconds |

**Scaling note for 0.3 and Phase 3:** retrieval compares 1 query with N chunks, which is **O(N·d)** for an exact brute-force scan. For a few hundred chunks that's trivial. An approximate index (HNSW in pgvector) trades a little recall for roughly logarithmic search time, and only matters at much larger N. We'll measure before adding one.

---

## 6. Entry point C: `python -m phase0.rag "question"` (Milestone 0.3)

```
[1] main(argv=["When do the hostel gates close on Sunday?"])            phase0/rag.py
 ├─ blank question → prints usage, returns 2 (before any API call)
 ├─[2] load_dotenv → load_gemini_settings → GeminiSettings              (same as A[2]–[3])
 │     ConfigError → stderr, returns 1
 ├─[3] create_client(settings) → genai.Client                           phase0/llm_call.py
 ├─[4] EmbeddingCache(.cache/embeddings.json)                           phase0/embeddings.py
 │
 │  ═══ INDEXING PHASE ═══
 ├─[5] load_documents(data/college_docs)                                phase0/documents.py
 │     sorted(glob("*.md")) → _parse_markdown(path) ×5: "# Heading" → title, rest → text
 │     └─► list[Document(doc_id, title, text)], 5 items       ── back to [1]
 ├─[6] chunk_documents(documents, size=80, overlap=20)                  phase0/chunking.py
 │     └─ chunk_document(doc) ×5
 │          re.finditer(r"\S+") → (start, end) of every word
 │          loop: window of 80 words → slice of the ORIGINAL text → Chunk
 │                window reached the last word? → return, else start += 60
 │     └─► list[Chunk(chunk_id="hostel_rules#0", doc_id, title, text)], 18 items
 ├─[7] build_index(client, chunks, model, dimensions=768, cache)        phase0/retrieval.py
 │   ├─ format_document(text, title) → "title: Hostel Rules | text: ..."
 │   ├─ embed_texts(...)    → same path as B[7]; first run: 18 texts, later runs: 0
 │   │     └─► ndarray (18, 768)
 │   ├─ VectorIndex(...) → __post_init__: len(chunks) == len(vectors)? else ValueError
 │   └─► VectorIndex(chunks, vectors, model, dimensions)      ── back to [1]
 │
 │  ═══ QUERY PHASE ═══
 ├─[8] answer_question(client, question, index, settings, cache, k=3)   phase0/rag.py
 │   ├─[8a] retrieve(client, question, index, k=3, cache)               phase0/retrieval.py
 │   │   ├─ format_query(q) → "task: search result | query: When do ..."
 │   │   ├─ embed_texts([...])[0]  → POST /v1/models/gemini-embedding-2:batchEmbedContents
 │   │   │     uses index.model and index.dimensions → ndarray (768,)
 │   │   ├─ rank_chunks(query_vector, index, k=3)
 │   │   │     scores = (V @ q) / (row norms × ‖q‖)           → (18,)
 │   │   │     np.argsort(-scores, kind="stable")[:3]         → best 3 row numbers
 │   │   └─► [RetrievedChunk(chunk, score=0.766, rank=1), ...]  ── back to [8]
 │   ├─[8b] build_prompt(question, retrieved)
 │   │     └─ build_context: html.escape each chunk, wrap in <source id="S1" ...>
 │   │     └─► str: "<sources>...</sources>\n\nQuestion: ..."   ── back to [8]
 │   ├─[8c] build_request(prompt, settings, system_instruction=RAG_SYSTEM_INSTRUCTION)
 │   │     └─► dict (same shape as A[5])
 │   ├─[8d] generate(client, request) → POST /v1/interactions → parse → LLMResult  (= A[7])
 │   ├─ found = text is not blank AND NOT_FOUND_MESSAGE not in text
 │   └─► RagAnswer(question, text, found, retrieved, llm)     ── back to [1]
 │
 └─[9] prints the retrieved chunks, the answer and token counts → returns 0
```

**Cost by stage** (N chunks, d dimensions, W words; one measured run)

| Step | Big-O | Measured |
|---|---|---|
| [4] load cache | O(file size) | 17 ms (1.1 MB, 108 vectors) |
| [5] load documents | O(characters) | 0.9 ms |
| [6] chunk | O(W · S/(S−O)) | 0.8 ms |
| [7] build index | O(N·(chunk length + d)) + quota for uncached chunks | 0.4 ms cached; 18 quota units the first time |
| **[8a] embed the question** | 1 HTTP call | **598 ms**, 1 quota unit (0 if asked before) |
| [8a] rank | O(N·d) + O(N log N) | 0.2 ms |
| [8b] build prompt | O(prompt length) | 0.01 ms |
| **[8d] generate** | 1 HTTP call | **820–1,270 ms**, 465–542 input tokens, 1 of 500 daily chat requests |

**Variant: `python -m phase0.chunking_experiment`** repeats [5]–[8a] for four (size, overlap) settings, then calls `evidence_rank()` to find which rank holds the known evidence sentence. It never reaches [8b]–[8d], so it makes **no chat calls**. First run: 104 embedding units. Later runs: 0.

---

## 7. Entry point D: `python -m phase0.limitations` (Milestone 0.4)

```
[1] main()                                                              phase0/limitations.py
 ├─[2] settings → client → EmbeddingCache → load_documents              (same as C[2]–[5])
 ├─[3] prepare(scenario) × 8, one after another (the cache file has a single writer)
 │     ├─ use_rag=False → build_request(question, CARELESS_INSTRUCTION)
 │     └─ otherwise    → chunk_documents → build_index → retrieve → build_prompt → build_request
 │     └─► tuple(documents, chunks, retrieved, request)       ── back to [1]
 ├─[4] ThreadPoolExecutor(4).map(generate, ...)  → 8 × POST /v1/interactions, 4 at a time
 │     └─► list[LLMResult] in the original order              ── back to [1]
 └─[5] diagnose(answer, abstained, facts, evidence, documents, chunks, retrieved) × 8
       looks for the evidence in: documents → chunks → retrieved chunks
       └─► Stage: the EARLIEST place where it was lost        ── back to [1], printed
```

**Cost:** 8 chat requests, about 3.5 s in total once embeddings are cached. `diagnose()` is O(evidence strings × text length): microseconds.

---

## 8. Entry point E: `python -m pytest` and how the fakes plug in

```
pytest
 ├─ reads pyproject.toml → testpaths=tests, pythonpath=., addopts -m "not live and not eval"
 ├─ collection: imports every tests/**/test_*.py
 │     (imports phase0.* modules → a missing module = collection ERROR, our TDD "red")
 ├─ marker filter: 128 selected, 4 live tests deselected
 └─ for each test: inject fixtures (e.g. tmp_path = fresh temporary folder) → run → assert

Example: test_cached_texts_are_not_sent_again
 ├─ cache = EmbeddingCache(tmp_path/"c.json"); client = FakeEmbeddingClient()
 ├─ embed_texts(client, ["a","bbb"], ...)          ── real embed_texts code runs
 │    └─ client.models.embed_content(...)          ── lands in FakeEmbeddingClient._embed_content
 │         records {"texts": ["a","bbb"], ...} in client.calls; returns SimpleNamespace vectors
 ├─ embed_texts(client, ["bbb","cc","a"], ...)
 │    └─ only "cc" is missing → fake records {"texts": ["cc"]}
 └─ assert client.calls[1]["texts"] == ["cc"]  and the row order is [bbb, cc, a]
```

`embed_texts` **doesn't know** whether the client is real or fake. That's dependency injection plus duck typing, and it's why we can prove caching and batching behaviour without spending any quota.

**Live tests** (`pytest -m live`) run the same code against the real API, and assert on **structure**: non-empty text, token counts above 0, shape (2, 768), length-1 vectors, and two texts giving two different vectors.

---

## 9. Debugging map: symptom → layer → where to fix

| Symptom | Layer | Where to look | Likely cause / fix |
|---|---|---|---|
| `ModuleNotFoundError: No module named 'phase0'` | Runtime | §2 step 2 | Not run from the project root, or the venv's python isn't used |
| `Configuration error: ... GEMINI_X is missing` | Config | `config._require` | `.env` missing the variable or blank. Check a hidden **BOM** on line 1 (first bytes 239,187,191). |
| HTTP **401** UNAUTHENTICATED | Provider | `create_client` → key | Wrong or revoked key. A new auth key needs about 1 minute to activate. |
| HTTP **400** | Provider | `build_request` | Unknown model ID, or an unsupported `generation_config` value (e.g. `thinking_level`) |
| HTTP **429** RESOURCE_EXHAUSTED, even after retries | Provider / quota | `RETRY_OPTIONS`, AI Studio dashboard | Chat RPD 500, or embeddings 1,000 **texts** a day. Use the cache, wait for midnight Pacific time, or reduce calls. |
| Hangs then fails after about 30s per attempt | Network | `REQUEST_TIMEOUT_MS` | Network problem. The timeout stops it hanging forever. |
| `ValueError: Question is empty` traceback | Our code | `build_request`; `main` doesn't catch it | Blank argument, e.g. `"  "`. **Known gap:** `main` doesn't catch it yet. Fix in Phase 1 input validation. |
| `EmbeddingError: returned 1 vectors, expected N` | Our code / SDK | `_request_embeddings` | Texts not wrapped one `Content` each (aggregation) |
| All similarities look high (about 0.7+) | Concept, not a bug | §5 results | The model's narrow cone. Compare **ranks**; calibrate thresholds on labelled data. |
| Odd similarities after changing model or prefix | Data | `format_*`, `EmbeddingCache._key` | Mixed prefixes (similarity vs query/document). The cache key includes model and dimensions, so old vectors are never mixed in. Delete `.cache/` to start fresh. |
| Different answer wording every run | Concept | — | Non-determinism. Tests check structure, not exact strings. |
| RAG: wrong answer or "could not find this" | Retrieval or generation | Print `RagAnswer.retrieved` **first** | Evidence missing from the chunks → chunk size, overlap, K. Evidence present → prompt or model. |
| RAG: "not found", but the documents have it (false abstention) | Usually retrieval | `limitations.diagnose`, then `retrieve` with a large K to see the evidence's rank | The question matched the topic, not the answer. Improve the ranking before raising K. |
| RAG: the answer is right but incomplete | Retrieval | Same | The evidence is spread over more chunks than K |
| RAG: correct citation, wrong fact | Source | `data/college_docs/` | Outdated document. No code change fixes it. |
| RAG: evidence in no single chunk | Chunking | `chunking.chunk_document` | A boundary cut the sentence. Raise the overlap or change strategy. |
| RAG: a citation doesn't support the answer | Generation / chunking | Compare the answer with the chunk text | A chunk that lost its heading, or a wrong claim by the model |
| `ValueError: Index mismatch` | Retrieval | `VectorIndex.__post_init__` | Chunks and vectors built from different inputs |
| `except errors.APIError` misses a chat failure | Provider | See the box below | Chat and embedding calls raise unrelated exception types |
| A test passes but the real API fails | Test layer | `tests/live` | Mocks prove *our* logic only. Run `pytest -m live`. |

**Retries and exceptions, measured** (SDK 3.12.0 against a local fake server, 2026-12-25):

| | Chat (`interactions.create`) | Embeddings (`models.embed_content`) |
|---|---|---|
| HTTP 429 | 4 attempts, waits of 1.6s, 2.1s, 4.6s | 4 attempts, waits of 1.9s, 2.1s, 4.0s |
| HTTP 400 | 1 attempt, no retry | 1 attempt, no retry |
| Exception after a 429 | `RateLimitError`, status in `.status_code` | `errors.ClientError`, status in `.code` |
| Is it a `google.genai.errors.APIError`? | **No** | Yes |

So one `except errors.APIError` does **not** cover both. Phase 1's provider adapter will turn both into a single error type of our own.

---

## 10. Changelog of this reference

| Date | Milestone | Added |
|---|---|---|
| 2026-12-25 | 0.0–0.2 (written retroactively) | Technique identity map, runtime layers, dependency graph, traces A–C, cost tables, debugging map |
| 2026-12-25 | 0.3 | RAG trace (§6), 0.3 module diagram, RAG rows in the debugging map, measured retry and exception behaviour. **Correction:** the SDK calls API version `v1`, not `v1beta`. |
| 2026-12-26 | 0.4 | Limitations trace (§7), three rows in the debugging map |
