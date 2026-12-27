"""A language model and a retriever without a network or database."""

import json
import re
from collections.abc import Sequence
from typing import Any
from zlib import crc32

from app.database.models import EMBEDDING_DIMENSIONS
from app.llm.base import Generation, LLMError
from app.rag.retrieval import Passage

FILLER = {"the", "a", "is", "at", "when", "do", "does", "what", "of", "for", "and", "on", "to", "in"}


def word_vector(text: str) -> list[float]:
    """Texts that share words get similar vectors, so searching gives sensible results."""
    vector = [0.0] * EMBEDDING_DIMENSIONS
    vector[0] = 0.01  # Never all zeros: cosine distance would be undefined.
    for word in re.findall(r"[a-z0-9]+", text.lower()):
        if word not in FILLER:
            vector[crc32(word.encode()) % EMBEDDING_DIMENSIONS] += 1.0
    return vector


def draft(answer: str = "They close at 10 PM.", evidence: Sequence[tuple[str, str]] = (("S1", "Gates close at 10 PM."),),
          *, coverage: str = "full") -> str:
    """What the model returns: JSON with (source, quote) pairs."""
    quotes = [{"source": source, "quote": quote} for source, quote in evidence]
    return json.dumps({"evidence": quotes, "coverage": coverage, "answer": answer})


NOTHING_FOUND = draft("", [], coverage="none")
INVENTED = draft("They close at 9 PM.", [("S1", "Gates close at 9 PM.")])


class FakeLLM:
    """Gives `answers` one after the other, repeating the last."""

    chat_model = "fake-chat"
    embedding_model = "fake-embedding"

    def __init__(self, *answers: str, embed_error: LLMError | None = None,
                 generate_error: LLMError | None = None) -> None:
        self.answers = answers or (draft(),)
        self.embed_error, self.generate_error = embed_error, generate_error
        self.embedded: list[str] = []
        self.prompts: list[str] = []
        self.closed = False

    async def embed_documents(self, passages: Sequence[tuple[str, str]]) -> list[list[float]]:
        if self.embed_error:
            raise self.embed_error
        self.embedded += [text for _, text in passages]
        return [word_vector(f"{title} {text}") for title, text in passages]

    async def embed_queries(self, questions: Sequence[str]) -> list[list[float]]:
        if self.embed_error:
            raise self.embed_error
        return [word_vector(question) for question in questions]

    async def generate(self, system_instruction: str, prompt: str, *, schema: dict[str, Any]) -> Generation:
        self.prompts.append(prompt)
        if self.generate_error:
            raise self.generate_error
        text = self.answers[min(len(self.prompts), len(self.answers)) - 1]
        return Generation(text, input_tokens=100, output_tokens=10, thought_tokens=5)

    async def close(self) -> None:
        self.closed = True


PASSAGES = [Passage("hostel_rules", "Hostel Rules", 2, "Gates close at 10 PM.", 0.81),
            Passage("fee_structure", "Fee Structure", 0, "Fees are due in July.", 0.6)]


class FakeRetriever:
    def __init__(self, error: Exception | None = None) -> None:
        self.error = error
        self.questions: list[str] = []
        self.earlier: list[list[str]] = []

    async def find(self, question: str, earlier: Sequence[str] = ()) -> list[Passage]:
        self.questions.append(question)
        self.earlier.append(list(earlier))
        if self.error:
            raise self.error
        return PASSAGES
