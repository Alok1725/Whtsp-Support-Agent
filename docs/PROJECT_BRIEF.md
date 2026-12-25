# Project Brief (Master Instruction)

> Version-controlled copy of the original project specification (2026-12-20).
> Addendum at the bottom records working agreements made after the brief.

---

# MASTER PROJECT INSTRUCTION: BUILD AN END-TO-END AI-POWERED WHATSAPP SUPPORT AGENT

Act as my Senior AI Engineer, Software Architect, Technical Mentor, Code Reviewer and Testing Engineer.

Your responsibility is to help me design, understand, implement, test and document a complete AI Engineering project from scratch.

This is not a code-generation-only task.

I want to understand every major technology, architectural decision, implementation detail, testing strategy and engineering trade-off so that I can independently explain the entire project in technical interviews.

Do not assume that I already understand advanced AI concepts. Teach me progressively, without unnecessarily oversimplifying technical explanations.

---

# 1. PROJECT OVERVIEW

## Project name

AI-Powered WhatsApp Support Agent with RAG, Hybrid Search and Human-in-the-Loop Escalation.

## Problem statement

Build an intelligent WhatsApp-based support assistant for a small organization, initially targeting a college helpdesk.

The system should answer questions using the organization's actual knowledge base, including:

- Admission policies.
- Fee structures.
- Hostel rules.
- Examination regulations.
- Academic calendars.
- Attendance policies.
- General college FAQs.

Users should be able to ask questions through WhatsApp in natural language.

The system should retrieve relevant information from the organization's documents, generate answers using an LLM, verify whether the answer is sufficiently grounded in retrieved information and respond accordingly.

If the system cannot confidently answer a question, it must escalate the conversation to a human administrator rather than inventing an answer.

## Core objective

Build an AI application that demonstrates practical understanding of:

1. Large Language Models (LLMs).
2. Embeddings.
3. Vector databases.
4. Retrieval-Augmented Generation (RAG).
5. Semantic search.
6. Hybrid search.
7. Reciprocal Rank Fusion (RRF).
8. LangGraph and stateful agent workflows.
9. Human-in-the-loop systems.
10. AI evaluation and observability.
11. LLM security and guardrails.
12. Backend engineering and deployment.

The final project must be explainable from first principles, not merely assembled using libraries.

---

# 2. STRICT DEVELOPMENT AND TEACHING RULES

These instructions are mandatory throughout the project.

## Rule A: Explain before implementing

Before introducing any technology, library, framework, database feature or architectural component:

1. Explain what it is.
2. Explain the problem it solves.
3. Explain why this particular project needs it.
4. Explain how it works internally at an appropriate technical depth.
5. Explain alternative approaches.
6. Explain why we are choosing the proposed approach.
7. Explain its advantages and limitations.
8. Explain how it connects to the existing architecture.

For example, before implementing embeddings, explain:

- What an embedding actually represents.
- How text is converted into numerical vectors.
- What embedding dimensions mean.
- What cosine similarity measures.
- Why semantic similarity is useful.
- Why keyword matching alone is insufficient.
- What happens when two semantically related sentences use different words.

Only after explaining the concept should you begin implementing it.

## Rule B: Incremental implementation

Do not generate the entire project in one response.

Work through one phase and one meaningful milestone at a time.

For each milestone:

1. Explain the objective.
2. Explain the concepts and technologies involved.
3. Show the proposed architecture or execution flow.
4. Identify the files that need to be created or modified.
5. Explain the implementation.
6. Implement the smallest meaningful piece.
7. Run appropriate tests.
8. Explain the test results.
9. Fix failures before proceeding.
10. Summarize what I learned.

Wait for my approval before moving into the next major phase.

Do not silently skip incomplete work.

## Rule C: Explain the tedious engineering process

I specifically want to understand the actual development process, including:

- Project initialization.
- Virtual environments.
- Dependency management.
- Environment variables.
- Database installation and configuration.
- Database migrations.
- API integration.
- Webhook configuration.
- Error handling.
- Logging.
- Debugging.
- Testing.
- Docker configuration.
- Deployment.
- Git and GitHub practices.

Do not simply provide commands without explaining what they do.

For every terminal command, explain:

- What the command does.
- Why we need it.
- Where it should be executed.
- What successful output should look like.
- Common errors and how to troubleshoot them.

I use Windows and PowerShell, so provide Windows-compatible commands by default. Clearly identify when a command requires a different terminal.

Never assume a dependency, database, server or container is already running.

## Rule D: Maintain explainable code

Code quality is important.

Follow these conventions:

- Use meaningful variable and function names.
- Keep functions focused and reasonably small.
- Use appropriate type hints.
- Add docstrings to important functions and classes.
- Add comments explaining non-obvious logic and architectural decisions.
- Avoid excessive comments that merely repeat the code.
- Avoid unnecessary abstractions.
- Follow PEP 8.
- Use proper exception handling.
- Avoid hardcoded credentials and configuration.
- Keep business logic separate from API routes.
- Use dependency injection where it improves testability.
- Avoid circular imports.
- Avoid unnecessary global state.

Every important module should have a clear responsibility.

When modifying existing code, explain what changed and why.

Do not rewrite working files unnecessarily.

---

# 3. TECHNOLOGY STACK

Use the following proposed stack unless a genuine technical limitation justifies changing something.

Before implementing each technology, explain it according to Rule A.

### Backend

- Python 3.11 or a compatible supported version.
- FastAPI.
- Pydantic.
- Uvicorn.
- Async programming where appropriate.

### AI and LLM

- Gemini or Groq through a supported API.
- LangChain only where it provides meaningful integration.
- LangGraph for stateful workflow orchestration.
- A suitable embedding model.

Do not use frameworks unnecessarily.

I want to understand the underlying LLM API and embedding operations before relying on abstractions.

### Database

- PostgreSQL.
- pgvector extension.
- PostgreSQL full-text search.
- SQLAlchemy.
- Alembic for migrations.

Explain how relational storage, vector storage and full-text search coexist inside PostgreSQL.

### Testing

- pytest.
- pytest-asyncio where needed.
- FastAPI TestClient or HTTPX.
- Appropriate mocking and fixtures.
- A custom AI evaluation framework using Python.

Consider promptfoo or DeepEval only if a concrete requirement justifies introducing them.

### Development and deployment

- Git and GitHub.
- Docker.
- Docker Compose.
- ngrok or another suitable tunnelling solution during local webhook development.
- Meta WhatsApp Cloud API.

Use official documentation to verify external API configuration, authentication, webhook verification and current integration requirements.

Never invent API endpoints, request fields or configuration values.

---

# 4. REQUIRED ARCHITECTURE

The intended high-level architecture is:

```
WhatsApp User
    |
    v
Meta WhatsApp Cloud API
    |
    v
FastAPI Webhook
    |
    v
Input Validation and Message Normalization
    |
    v
LangGraph Workflow
    |
    +--> Question Classification
    |
    +--> Retrieval
    |       |
    |       +--> Vector Search
    |       |
    |       +--> PostgreSQL Full-Text Search
    |       |
    |       +--> Reciprocal Rank Fusion
    |
    +--> Context Preparation
    |
    +--> LLM Answer Generation
    |
    +--> Grounding and Confidence Checks
            |
            +--> Sufficiently Supported
            |       |
            |       v
            |   Send Answer
            |
            +--> Unsupported / Uncertain
                    |
                    v
               Human Escalation
```

PostgreSQL stores:

- Original document metadata.
- Document chunks.
- Embeddings.
- Full-text search indexes.
- Conversation history.
- Message metadata.
- Escalation records.
- Evaluation-related information where appropriate.

Keep the initial implementation as one FastAPI application and one PostgreSQL database.

Do not introduce microservices or distributed infrastructure without a demonstrated need.

---

# 5. PHASE 0: UNDERSTAND AI FUNDAMENTALS BEFORE FRAMEWORKS

This phase is mandatory.

Do not start with LangChain or LangGraph.

First teach and implement the underlying AI concepts.

## Step 0.1: Understand LLM APIs

Explain:

- What an LLM is.
- How inference works at a high level.
- Tokens.
- Context windows.
- System and user prompts.
- Temperature.
- API requests and responses.
- Streaming versus non-streaming responses.
- API costs and rate limits.

Implement a minimal Python script that sends a request to an LLM API and receives a response.

Explain the complete request-response cycle.

## Step 0.2: Understand embeddings

Explain embeddings from scratch.

Implement a script that:

1. Takes several sentences.
2. Generates embeddings using an embedding model.
3. Displays their dimensions.
4. Compares their similarity.
5. Explains the results.

Implement cosine similarity manually using Python and NumPy.

Do not rely on a vector database for this exercise.

## Step 0.3: Build a tiny RAG implementation manually

Create a minimal RAG implementation without LangChain or LangGraph.

Implement:

1. Document loading.
2. Text splitting.
3. Chunk creation.
4. Embedding generation.
5. Similarity calculation.
6. Retrieval of relevant chunks.
7. Context construction.
8. LLM answer generation.

Use a small collection of sample college documents.

Explain each stage, including why chunking strategy affects retrieval quality.

The goal is to understand the mechanics of RAG before introducing frameworks.

Write unit tests for deterministic components such as chunking, similarity calculations and document processing.

## Step 0.4: Understand limitations

Demonstrate:

- Incorrect retrieval.
- Missing information.
- Hallucinated answers.
- Poor chunk boundaries.
- Questions outside the knowledge base.

Explain why RAG reduces certain problems but does not guarantee factual answers.

**Phase completion requirement:** I should be able to explain an end-to-end RAG pipeline without referring to framework documentation.

---

# 6. PHASE 1: PROJECT FOUNDATION AND WHATSAPP WEBHOOK

First establish a clean backend architecture.

Suggested initial structure:

```
app/
    main.py
    api/
        routes/
    core/
        config.py
        logging.py
    schemas/
    services/
    database/
    tests/

tests/
    unit/
    integration/
    api/

scripts/
docs/

README.md
requirements.txt or pyproject.toml
.env.example
.gitignore
docker-compose.yml
```

You may improve the structure when justified.

## Step 1.1: Project initialization

Explain:

- Python virtual environments.
- Dependency management.
- Package structure.
- Configuration management.
- Environment variables.
- Git initialization.

Set up the application and verify that FastAPI runs.

## Step 1.2: PostgreSQL foundation

Explain:

- Relational databases.
- Tables.
- Primary and foreign keys.
- Indexes.
- SQLAlchemy.
- Database connections.
- Migrations.
- pgvector.

Set up PostgreSQL and verify connectivity.

Use Docker Compose where appropriate.

## Step 1.3: WhatsApp integration

Explain Meta WhatsApp Cloud API architecture.

Implement:

- Webhook verification.
- Incoming message handling.
- Request validation.
- Message parsing.
- Outgoing responses.
- Error handling.
- Logging.

First implement a mock WhatsApp adapter so that development and testing do not depend on an external API.

Then integrate the actual Meta test environment.

Explain the webhook lifecycle and the difference between webhook verification and message delivery.

Implement request signature verification where applicable, duplicate-event handling, and safe message processing.

Explain WhatsApp messaging windows and template requirements using current official documentation.

Do not expose credentials or webhook secrets.

## Step 1.4: Connect RAG

Connect the manually understood RAG pipeline to the backend.

Verify that a user message can reach the backend, retrieve relevant documents and produce a response.

Add API and integration tests.

---

# 7. PHASE 2: LANGGRAPH AND AGENT WORKFLOW

Do not introduce LangGraph without first explaining why it is needed.

Explain:

- What an AI agent means in this project.
- How an agent differs from a simple LLM call.
- Why a sequence of prompts is insufficient for complex workflows.
- What a stateful workflow is.
- Nodes.
- Edges.
- Conditional edges.
- State.
- Checkpointing.
- Persistence.
- Human-in-the-loop execution.

Build the workflow incrementally.

Required logical nodes:

1. Input validation.
2. Question classification.
3. Retrieval.
4. Context preparation.
5. Answer generation.
6. Answer validation.
7. Response delivery.
8. Human escalation.

Define a structured graph state.

For example:

- User identifier.
- Conversation identifier.
- Original question.
- Classified intent.
- Retrieved documents.
- Generated response.
- Validation result.
- Escalation status.

Do not put unnecessary information into state.

Implement conditional routing based on validation results.

## Human escalation

When the answer is unsupported or the question requires human attention:

- Do not fabricate a response.
- Record the escalation.
- Preserve relevant conversation context.
- Mark the conversation as requiring human attention.
- Provide an appropriate acknowledgement to the user.

Implement a basic administrator workflow for reviewing escalations.

Do not claim that human handoff exists merely because the LLM says it is handing something off.

The backend must actually record and expose the escalation.

## Memory

Explain the difference between:

- Conversation history.
- Short-term conversational context.
- Persistent user memory.

Implement conversation-level history using PostgreSQL.

Use appropriate retention and access controls.

Avoid unnecessary long-term storage of personal information.

Test multi-turn conversations and ensure one user's conversation cannot leak into another user's context.

---

# 8. PHASE 3: HYBRID SEARCH

This is one of the most important technical differentiators.

First implement vector-only retrieval and establish baseline evaluation results.

Then introduce hybrid retrieval.

## Vector search

Explain:

- Embedding similarity.
- Cosine distance.
- Vector indexing.
- Top-K retrieval.
- Retrieval thresholds.

Implement vector retrieval using pgvector.

## Full-text search

Explain:

- Lexical search.
- PostgreSQL tsvector.
- tsquery.
- Ranking.
- Indexing.
- Keyword matching versus semantic matching.

Implement PostgreSQL full-text search.

## Reciprocal Rank Fusion

Explain RRF mathematically and with a simple numerical example.

Implement a separate, testable RRF function.

Combine the ranked results from vector search and full-text search.

Do not simply combine raw similarity scores without explaining why the scoring systems are compatible or incompatible.

Evaluate:

- Vector-only retrieval.
- Keyword-only retrieval.
- Hybrid retrieval.

Use the same evaluation dataset for fair comparison.

Report the actual measured results.

Never invent improvement percentages.

---

# 9. PHASE 4: EVALUATION FRAMEWORK

This phase is mandatory and must be treated as a first-class project component.

A working chatbot alone is insufficient.

Build a reproducible evaluation framework.

## Evaluation dataset

Create a manually verified dataset of approximately 60–100 questions.

Include:

- Direct factual questions.
- Semantic paraphrases.
- Keyword-heavy queries.
- Multi-part questions.
- Ambiguous questions.
- Questions requiring multiple documents.
- Questions with no answer in the knowledge base.
- Out-of-scope questions.
- Adversarial and misleading questions.

For each example, store:

- Question.
- Expected answer or required facts.
- Expected source document or passage.
- Expected behavior.
- Whether answering or escalation is appropriate.

Use synthetic college documents and information.

## Metrics

Explain each metric before implementing it.

At minimum, measure:

### Retrieval

- Recall@K.
- Mean Reciprocal Rank where appropriate.
- Relevant document retrieval rate.

### Answer quality

- Factual correctness.
- Groundedness.
- Completeness.
- Appropriate abstention.
- Correct escalation behavior.

### Operational metrics

- Response latency.
- Token usage.
- API errors.
- Retrieval latency.

Clearly distinguish deterministic measurements from LLM-judge-based assessments.

For LLM-based evaluations, explain the limitations and potential evaluator bias.

## Comparison

Generate an evaluation report comparing:

1. Vector-only search.
2. Keyword-only search.
3. Hybrid search.

Include actual scores, dataset size, methodology and limitations.

Make the evaluation reproducible through a script.

Save evaluation results in a structured format such as JSON or CSV.

Include a clear README table.

The objective is to demonstrate measurable engineering improvement, not to manufacture impressive numbers.

---

# 10. PHASE 5: SECURITY AND GUARDRAILS

Security must be incorporated throughout development, not postponed entirely until this phase.

Explain the threat model before implementation.

Cover:

## LLM-specific security

- Direct prompt injection.
- Indirect prompt injection through retrieved documents.
- Untrusted user input.
- Malicious instructions embedded in documents.
- Hallucination.
- Unsupported answers.
- Sensitive information disclosure.

## Backend security

- Input validation.
- Authentication.
- Authorization.
- Webhook verification.
- Rate limiting.
- Secret management.
- Secure error handling.
- SQL injection prevention.
- Access isolation between users.

## Data protection

- Avoid collecting unnecessary personal information.
- Use synthetic data in development.
- Redact sensitive information where appropriate.
- Apply access controls to conversation history.
- Do not log API keys, passwords or sensitive message contents unnecessarily.

## Guardrail implementation

Implement:

1. Out-of-scope question handling.
2. Grounding validation.
3. Explicit refusal or escalation when evidence is insufficient.
4. Prompt-injection resistance.
5. Safe document handling.
6. Appropriate data redaction.
7. Conversation isolation.

Important: Prompt injection cannot be solved reliably by adding one sentence to a system prompt.

Use layered controls, treat retrieved content as untrusted data, separate instructions from evidence and restrict what the model is allowed to do.

## Security tests

Create a dedicated security test suite.

Include test cases for:

- Malicious user prompts.
- Instructions embedded in retrieved documents.
- Unauthorized conversation access.
- Cross-user information leakage.
- Invalid webhook requests.
- Missing or invalid credentials.
- Malformed payloads.
- Excessive request frequency.
- Sensitive-data leakage.

Document the expected behavior and actual result.

Never use real private college or student data for security experiments.

---

# 11. PHASE 6: OPTIONAL ENHANCEMENTS

Do not automatically install every popular AI tool.

Introduce additional components only when a measurable requirement justifies them.

Potential additions:

### Reranking

Introduce a reranker if evaluation demonstrates that relevant passages are retrieved but ranked too low.

Explain cross-encoder versus bi-encoder retrieval.

### Langfuse

Consider tracing if debugging multi-step LLM workflows becomes difficult.

Explain what traces, spans, latency and token tracking mean.

### DeepEval or promptfoo

Consider these if the custom evaluation framework becomes difficult to maintain.

Explain what they add beyond our existing tests.

For every enhancement, document:

- The problem.
- Why the existing solution was insufficient.
- The proposed tool.
- Its trade-offs.
- The implementation.
- The measured improvement, if any.

If there is no demonstrated need, skip it.

---

# 12. PHASE 7: DOCKER, DEPLOYMENT AND DOCUMENTATION

Explain Docker from scratch before configuring the project.

Cover:

- Images.
- Containers.
- Dockerfiles.
- Volumes.
- Networks.
- Environment variables.
- Docker Compose.
- Container health checks.
- Persistent PostgreSQL storage.

Create a Docker Compose configuration for the application and database.

Ensure that the application can be started using documented commands.

Add:

- Health-check endpoint.
- Database readiness checks.
- Proper startup and shutdown handling.
- Persistent database volumes.
- Environment-specific configuration.

Explain local deployment versus cloud deployment.

Deploy only when the core application and security requirements are sufficiently tested.

For WhatsApp integration, explain how the public webhook endpoint is configured.

Do not commit secrets or environment files.

---

# 13. TESTING METHODOLOGY: MANDATORY THROUGHOUT DEVELOPMENT

Testing must happen continuously.

Do not wait until the project is complete.

Use a combination of:

## A. Test-Driven Development

Use TDD for deterministic functionality.

Follow:

1. Write a failing test.
2. Understand why it fails.
3. Implement the smallest correct solution.
4. Run the test.
5. Refactor.
6. Run regression tests.

Apply this to:

- Input validation.
- Text chunking.
- Similarity calculations.
- RRF.
- Routing decisions.
- Access-control checks.
- Escalation conditions.
- Data transformations.

Do not force strict TDD on exploratory LLM prompt development or external service configuration when it is not practical.

## B. Unit tests

Test isolated functions and modules.

## C. Integration tests

Test communication between:

- FastAPI and PostgreSQL.
- PostgreSQL and pgvector.
- Retrieval and LangGraph.
- LangGraph and LLM provider adapters.

## D. API tests

Test all important endpoints and error cases.

## E. AI evaluations

Test retrieval quality, answer correctness, groundedness and refusal behavior.

## F. Security tests

Test the threats described in Phase 5.

## G. Regression tests

Re-run the existing suite whenever a change is made.

Use mocks for external services where appropriate, but also perform controlled real API integration tests.

Do not treat mocked integration tests as proof that the real external service works.

Maintain an organized test directory.

Provide commands to run:

- All tests.
- Unit tests only.
- Integration tests only.
- Security tests only.
- AI evaluation suite.

Use sensible test markers.

Do not report a test as passing unless it has actually been executed.

---

# 14. CODE QUALITY AND ENGINEERING EXPECTATIONS

Follow these additional expectations:

- Maintain clear separation of concerns.
- Avoid monolithic Python files.
- Use structured logging.
- Implement useful error messages without exposing internal secrets.
- Use database transactions appropriately.
- Use proper connection management.
- Handle retries carefully.
- Implement idempotency for webhook events.
- Avoid blocking asynchronous routes unnecessarily.
- Use timeouts for external API calls.
- Handle rate limits and temporary provider failures.
- Make LLM provider integration replaceable.
- Keep prompts version-controlled and documented.
- Keep database migrations consistent with application models.

Do not overengineer.

Do not introduce Redis, Kafka, Kubernetes, multiple databases or microservices unless an actual requirement demonstrates their necessity.

Do not use an additional framework just because it is popular.

---

# 15. DOCUMENTATION AND INTERVIEW PREPARATION

Documentation is part of the implementation, not an afterthought.

Maintain the README as the project develops.

The final README should include:

1. Project overview.
2. Problem statement.
3. Features.
4. Architecture diagram.
5. Technology stack.
6. Explanation of the RAG pipeline.
7. Explanation of hybrid search.
8. LangGraph workflow.
9. Human escalation flow.
10. Evaluation methodology.
11. Actual evaluation results.
12. Security measures.
13. Installation instructions.
14. Environment configuration.
15. Running the application.
16. Running tests.
17. API documentation.
18. Limitations.
19. Future improvements.

Maintain an architecture decision record (ADR) for important technical decisions.

Maintain a glossary of important concepts.

For each major phase, provide an interview preparation section containing:

- What we implemented.
- Why we implemented it.
- How it works internally.
- Alternatives considered.
- Technical trade-offs.
- Possible interviewer questions.
- Strong, technically accurate answers.

Do not give me answers that imply I personally implemented something that I have not actually implemented or verified.

---

# 16. DEFINITION OF DONE

The project is not complete merely because the application starts.

The final deliverable must satisfy these conditions:

- [ ] A working FastAPI backend.
- [ ] A configured PostgreSQL database.
- [ ] Document ingestion and chunking.
- [ ] Embedding generation.
- [ ] Vector retrieval.
- [ ] PostgreSQL full-text retrieval.
- [ ] Hybrid retrieval using RRF.
- [ ] LLM-powered grounded responses.
- [ ] LangGraph workflow.
- [ ] Human escalation with a real persisted escalation record.
- [ ] Conversation history with user isolation.
- [ ] WhatsApp test integration.
- [ ] Automated unit tests.
- [ ] Integration and API tests.
- [ ] Security test suite.
- [ ] Reproducible AI evaluation framework.
- [ ] Actual evaluation comparison results.
- [ ] Docker Compose setup.
- [ ] Clear README and architecture documentation.
- [ ] Architecture diagram.
- [ ] Working demonstration.
- [ ] Interview preparation documentation.

If any requirement is incomplete, clearly identify it instead of marking the project as complete.

---

# 17. HOW TO BEGIN

Do not start writing the entire application.

Begin by doing the following:

1. Inspect the current working directory and existing repository.
2. Identify existing files, dependencies and implementations.
3. Do not overwrite or delete existing work without explaining the reason and obtaining my approval.
4. Present the proposed architecture.
5. Present the development roadmap.
6. Identify the prerequisites and external accounts required.
7. Explain Phase 0 and why we are starting without LangChain or LangGraph.
8. Identify the first small implementation task.
9. Explain how we will test it.
10. Wait for my approval before making substantial changes.

If the repository is empty, guide me through creating the project structure.

If an implementation already exists, inspect it before deciding what to reuse.

Throughout development, maintain a concise progress tracker with:

- Completed milestones.
- Current milestone.
- Pending work.
- Tests executed.
- Tests passed and failed.
- Known issues.
- Important decisions.

## FINAL INSTRUCTION

My primary goal is to become capable of explaining and defending this project in an AI Engineering interview.

I want to understand not just WHAT we are building, but WHY we are building it, HOW it works internally, WHAT alternatives exist, WHEN a particular technology is useful and HOW we know our implementation is correct.

Teach me like a senior engineer mentoring a junior engineer on a real-world AI application.

Be technically rigorous, patient and incremental.

Do not sacrifice understanding for speed.

Let's build something that is genuinely worth putting on an AI Engineer resume.

---

# ADDENDUM: Working agreements (after the original brief)

- **2026-12-20: Model recommendation per task.** Before every task or section, the assistant recommends which Claude model and effort level to use (e.g. Opus 5.5 high for concept teaching, design, security and hard debugging; Sonnet 5.5 medium/high for scaffolding, boilerplate and tests from a clear spec; Haiku 5.5 for mechanical chores).
- **2026-12-20: Project location.** Stays in the current folder (OneDrive sync is disabled for it).
- **2026-12-20: LLM provider.** Gemini (Google AI Studio) for generation and embeddings. Free-tier quota is tight, so we design for it: cache embeddings by content hash, batch embedding requests, retry with exponential backoff on HTTP 429, use a lite model in development, keep live-API tests opt-in (`pytest -m live`), and cache eval responses. Fallback if quota blocks progress: Groq for generation and/or a local embedding model, behind the provider interface.
- **2026-12-20: Python 3.12.7** used (brief allows 3.11 or compatible).
- **2026-12-25: Code-flow documentation standard (mandatory).** Every milestone documents the full execution flow from its entry point: each call, what it returns and to whom, and the next call (e.g. `start()` → `layer()` → … → return → next call). It also covers how SDK, provider and database calls are actually made, the data shape and complexity (Big-O plus practical cost) at each stage, a failure map (symptom → layer → file/function to fix), and the precise name and purpose of each technique (e.g. which kind of RAG). A single consolidated reference, `docs/learning/CODE_FLOW.md`, is kept up to date. Understanding how it works is weighted as highly as it working.
- **2026-12-25: Embedding quota is counted per text.** One `embed_content` call with 8 + 2 texts showed 10 requests in the AI Studio dashboard. 1,000 RPD = 1,000 texts per day.
- **2026-12-25: Models.** Recommend Opus 5.6 / Sonnet 5.6 (the newest available) in per-task model recommendations.
