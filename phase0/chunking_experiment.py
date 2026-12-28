"""Compare chunk sizes on a small labelled question set (retrieval only).

Run from the project root:
    python -m phase0.chunking_experiment

Makes no chat calls. A case is a hit when one retrieved chunk contains the
whole evidence sentence. Eight questions illustrate the trade-off; they are
far too few to prove that one setting is best (Phase 4 does that properly).
"""

import os

from dotenv import load_dotenv

from phase0.chunking import chunk_documents
from phase0.config import load_gemini_settings
from phase0.documents import load_documents
from phase0.embeddings import EmbeddingCache
from phase0.llm_call import create_client
from phase0.rag import CACHE_PATH, DIMENSIONS, DOCUMENTS_PATH, PHASE0_DOCUMENTS
from phase0.retrieval import RetrievedChunk, build_index, retrieve

# (size, overlap) in words
CONFIGS = [(25, 5), (80, 0), (80, 20), (200, 40)]

# (question, document, evidence sentence that must be retrieved whole)
CASES: list[tuple[str, str, str]] = [
    ("Until what time can I get back to my dorm on a Sunday?", "hostel_rules",
     "at 11:00 PM on Saturday and Sunday"),
    ("Can I use an iron in my room?", "hostel_rules",
     "Room heaters, induction cookers and electric irons are not allowed in rooms"),
    ("What is the penalty for paying semester fees late?", "fee_structure",
     "A late payment charge of Rs. 100 per day applies after the due date, up to a maximum of Rs. 3,000."),
    ("How much money do I get back if I quit in the first two weeks?", "fee_structure",
     "A student who withdraws within 15 days of the start of classes receives 80 percent of the tuition fee."),
    ("I failed a subject, when can I write it again?", "examination_regulations",
     "can take the supplementary examination, which is held in the first week of July."),
    ("How much does it cost to get my paper checked again?", "examination_regulations",
     "The revaluation fee is Rs. 500 per course"),
    ("I was ill and have 70 percent attendance, what can I do?", "attendance_policy",
     "The principal may condone a shortage for medical reasons if attendance is between 65 and 75 percent."),
    ("What do I need to finish before taking CS-302?", "course_catalogue",
     "The prerequisite is CS-202 Computer Organisation."),
]


def evidence_rank(retrieved: list[RetrievedChunk], evidence: str) -> int | None:
    """Rank of the first chunk holding the whole evidence, or None."""
    wanted = " ".join(evidence.split())
    for item in retrieved:
        if wanted in " ".join(item.chunk.text.split()):
            return item.rank
    return None


def main() -> None:
    load_dotenv()
    settings = load_gemini_settings(os.environ)
    client = create_client(settings)
    cache = EmbeddingCache(CACHE_PATH)
    documents = load_documents(DOCUMENTS_PATH, PHASE0_DOCUMENTS)

    print("Rank of the evidence chunk per question ('-' = in no single chunk)\n")
    print(f"{'size/overlap':<13}{'chunks':>7}  {'ranks Q1..Q8':<34}{'hit@1':>6}{'hit@3':>6}{'words@3':>9}")
    for size, overlap in CONFIGS:
        chunks = chunk_documents(documents, size=size, overlap=overlap)
        index = build_index(
            client, chunks, model=settings.embedding_model, dimensions=DIMENSIONS, cache=cache
        )
        ranks, words = [], 0
        for question, _, evidence in CASES:
            # Rank every chunk, so we also see evidence that just missed the top 3.
            results = retrieve(client, question, index, k=len(chunks), cache=cache)
            ranks.append(evidence_rank(results, evidence))
            words += sum(len(item.chunk.text.split()) for item in results[:3])
        shown = " ".join(f"{rank or '-':>3}" for rank in ranks)
        hits = [sum(1 for r in ranks if r and r <= k) for k in (1, 3)]
        print(f"{f'{size}/{overlap}':<13}{len(chunks):>7}  {shown:<34}"
              f"{hits[0]:>4}/8{hits[1]:>4}/8{words / len(CASES):>9.0f}")


if __name__ == "__main__":
    main()
