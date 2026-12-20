"""Milestone 0.2 experiment: semantic (embedding) vs lexical (word) similarity.

Run from the project root:
    python -m phase0.embeddings_demo

Each sentence is chosen to test one claim from docs/learning/0.2-embeddings.md.
Embeddings are cached in .cache/, so re-running costs no API quota.
"""

import os
import sys
from pathlib import Path

import numpy as np
from dotenv import load_dotenv

from phase0.config import ConfigError, load_gemini_settings
from phase0.embeddings import EmbeddingCache, embed_texts, format_for_similarity
from phase0.llm_call import create_client
from phase0.similarity import cosine_similarity_matrix, jaccard_similarity

DIMENSIONS = 768
CACHE_PATH = Path(".cache/embeddings.json")

SENTENCES: dict[str, str] = {
    "curfew_q": "What time do the hostel gates close at night?",
    "curfew_paraphrase": "When is the dormitory curfew?",
    "curfew_answer": "Hostel gates close at 10 PM on weekdays.",
    "hostel_fee_q": "How much is the hostel fee per semester?",
    "library_fee_q": "What is the late fee for overdue library books?",
    "unrelated": "The cricket team won the inter-college tournament.",
    "course_301": "Is course CS-301 a prerequisite for CS-405?",
    "course_302": "Is course CS-302 a prerequisite for CS-405?",
}

# (pair, the claim it tests)
PAIRS_TO_EXPLAIN: list[tuple[str, str, str]] = [
    ("curfew_q", "curfew_paraphrase", "paraphrase, few shared words"),
    ("curfew_q", "curfew_answer", "question vs its answer"),
    ("curfew_q", "hostel_fee_q", "same topic (hostel), different need"),
    ("hostel_fee_q", "library_fee_q", "shares 'fee', different meaning"),
    ("curfew_q", "unrelated", "unrelated baseline"),
    ("course_301", "course_302", "one character differs, different course"),
]


def main() -> int:
    load_dotenv()
    try:
        settings = load_gemini_settings(os.environ)
    except ConfigError as error:
        print(f"Configuration error: {error}", file=sys.stderr)
        return 1

    names = list(SENTENCES)
    texts = [format_for_similarity(SENTENCES[name]) for name in names]
    vectors = embed_texts(
        create_client(settings),
        texts,
        model=settings.embedding_model,
        dimensions=DIMENSIONS,
        cache=EmbeddingCache(CACHE_PATH),
    )

    print(f"Model: {settings.embedding_model}   shape: {vectors.shape}")
    print(f"Vector norms (1.0 = normalized): "
          f"min={np.linalg.norm(vectors, axis=1).min():.4f} "
          f"max={np.linalg.norm(vectors, axis=1).max():.4f}")
    print(f"First 5 values of '{names[0]}': {np.round(vectors[0][:5], 4)}")

    similarity = cosine_similarity_matrix(vectors)
    print("\nCosine similarity matrix:")
    short = [name[:10] for name in names]
    print(" " * 18 + " ".join(f"{s:>10}" for s in short))
    for name, row in zip(names, similarity):
        print(f"{name:>18} " + " ".join(f"{value:>10.3f}" for value in row))

    print("\nSemantic (cosine) vs lexical (Jaccard) for chosen pairs:")
    print(f"{'pair':<38} {'cosine':>7} {'jaccard':>8}  claim tested")
    for first, second, claim in PAIRS_TO_EXPLAIN:
        i, j = names.index(first), names.index(second)
        lexical = jaccard_similarity(SENTENCES[first], SENTENCES[second])
        print(f"{first + ' / ' + second:<38} {similarity[i, j]:>7.3f} "
              f"{lexical:>8.3f}  {claim}")

    off_diagonal = similarity[~np.eye(len(names), dtype=bool)]
    print(f"\nOff-diagonal cosine range: {off_diagonal.min():.3f} to "
          f"{off_diagonal.max():.3f} (note: 'unrelated' is not near 0)")
    return 0


if __name__ == "__main__":
    sys.exit(main())
