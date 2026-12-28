"""Retrieval metrics: is the evidence among the first K chunks, and how high?"""

from collections.abc import Sequence
from dataclasses import dataclass


def normalise(text: str) -> str:
    """Line breaks and capital letters don't matter when looking for evidence."""
    return " ".join(text.split()).casefold()


def evidence_ranks(
    found: Sequence[tuple[str, str]], evidence: Sequence[tuple[str, str]]
) -> list[int | None]:
    """The place (from 1) of the first chunk holding each evidence whole, or None.

    Both arguments are (document, text) pairs; `found` is in search order.
    """
    texts = [(document, normalise(text)) for document, text in found]
    return [
        next(
            (
                rank
                for rank, (found_in, text) in enumerate(texts, start=1)
                if found_in == document and normalise(wanted) in text
            ),
            None,
        )
        for document, wanted in evidence
    ]


@dataclass(frozen=True)
class Result:
    """One question: the rank of each piece of evidence it needs."""

    ranks: Sequence[int | None]

    def __post_init__(self) -> None:
        if not self.ranks:
            raise ValueError("A question without evidence cannot be scored.")

    def hit(self, k: int) -> float:
        """1 if at least one piece is in the first k."""
        return float(any(rank is not None and rank <= k for rank in self.ranks))

    def recall(self, k: int) -> float:
        """The share of the pieces that are in the first k."""
        return sum(rank is not None and rank <= k for rank in self.ranks) / len(self.ranks)

    def reciprocal_rank(self) -> float:
        """1 for the first place, 1/2 for the second, 0 if nothing was found."""
        return max((1 / rank for rank in self.ranks if rank is not None), default=0.0)


def mean(values: Sequence[float]) -> float:
    return sum(values) / len(values)
