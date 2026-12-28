"""Lexical retrieval: PostgreSQL full-text search for the words of the question.

Unlike vector search it tells EC-301 from EC-302 and returns nothing if no word
matches. It doesn't know that a bedroom is a room.
"""

import re

from sqlalchemy import Text, cast, func, select
from sqlalchemy.dialects.postgresql import TSQUERY
from sqlalchemy.ext.asyncio import AsyncSession

from app.database.models import TEXT_SEARCH_CONFIG, Chunk, Document
from app.rag.retrieval import Passage

# A code: one to three letters, then one to three digits. "EC 302" is one too, but
# "is 500" isn't, so with a space at most two letters count, and none of these words.
_WORDS = (
    "a|i|ad|ah|am|an|as|at|be|by|cm|do|go|he|if|in|is|it|kg|km|me|my|no|of|oh|ok|on|or|pm|"
    "re|rs|so|to|up|us|vs|we"
)
_CODE = re.compile(
    rf"\b(?:([a-z]{{1,3}})-?|(?!(?:{_WORDS})\b)([a-z]{{1,2}}) )(\d{{1,3}})\b", re.IGNORECASE
)


def join_codes(question: str) -> str:
    """EC-302, ec 302 and EC302 become one word, as `Chunk.search_words` stores it."""
    return _CODE.sub(lambda code: f"{code[1] or code[2]}{code[3]}", question)


async def keyword_search(session: AsyncSession, question: str, *, limit: int) -> list[Passage]:
    """The chunks with any word of the question, best first; possibly none.

    Requiring every word found the evidence for only 5 of 19 questions, any word for 15 (3.2).

    The score is `ts_rank`, which can't be compared with a cosine similarity.
    """
    # Ignores operators, so nothing a user types can be a syntax error.
    every = func.plainto_tsquery(TEXT_SEARCH_CONFIG, join_codes(question))
    any_word = cast(func.replace(cast(every, Text), "' & '", "' | '"), TSQUERY)
    rank = func.ts_rank(Chunk.search_words, any_word)
    rows = await session.execute(
        select(Document.source_key, Document.title, Chunk.chunk_index, Chunk.content, rank)
        .join(Document, Chunk.document_id == Document.id)
        .where(Chunk.search_words.bool_op("@@")(any_word))
        .order_by(rank.desc(), Chunk.id)
        .limit(limit)
    )
    return [Passage(key, title, index, text, score) for key, title, index, text, score in rows]
