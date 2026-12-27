"""Bring the database in line with the source documents.

A hash per document shows what changed, so unchanged ones cost no quota. All
embeddings are made before the transaction starts: if Gemini fails, nothing has
changed, and users never see a half-updated knowledge base.
"""

import hashlib
import json
from collections.abc import Sequence
from dataclasses import dataclass, field

from sqlalchemy import delete, select
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker

from app.database.models import EMBEDDING_DIMENSIONS, Chunk, Document
from app.llm.base import LanguageModel
from app.rag.documents import CHUNK_OVERLAP, CHUNK_SIZE, SourceDocument, split_text


@dataclass
class IngestionReport:
    added: list[str] = field(default_factory=list)
    updated: list[str] = field(default_factory=list)
    unchanged: list[str] = field(default_factory=list)
    removed: list[str] = field(default_factory=list)
    embedded_chunks: int = 0


async def ingest(
    sessions: async_sessionmaker[AsyncSession],
    llm: LanguageModel,
    documents: Sequence[SourceDocument],
) -> IngestionReport:
    """`documents` is the complete set: anything else in the database is removed."""
    async with sessions() as session:
        rows = await session.execute(select(Document.source_key, Document.content_hash))
        stored = {source_key: content_hash for source_key, content_hash in rows}

    report = IngestionReport(removed=sorted(stored.keys() - {d.source_key for d in documents}))
    changed: list[tuple[SourceDocument, str, list[str]]] = []
    for document in sorted(documents, key=lambda item: item.source_key):
        content_hash = _content_hash(document, llm.embedding_model)
        if stored.get(document.source_key) == content_hash:
            report.unchanged.append(document.source_key)
            continue
        group = report.updated if document.source_key in stored else report.added
        group.append(document.source_key)
        changed.append((document, content_hash, split_text(document.text)))

    passages = [(document.title, text) for document, _, texts in changed for text in texts]
    vectors = iter(await llm.embed_documents(passages) if passages else [])
    report.embedded_chunks = len(passages)

    async with sessions.begin() as session:
        # Deleting a document deletes its chunks (ON DELETE CASCADE).
        outdated = report.removed + report.updated
        await session.execute(delete(Document).where(Document.source_key.in_(outdated)))
        for document, content_hash, texts in changed:
            chunks = [
                Chunk(
                    chunk_index=index,
                    content=text,
                    embedding=next(vectors),
                    embedding_model=llm.embedding_model,
                )
                for index, text in enumerate(texts)
            ]
            session.add(
                Document(
                    source_key=document.source_key,
                    title=document.title,
                    content_hash=content_hash,
                    chunks=chunks,
                )
            )
    return report


def _content_hash(document: SourceDocument, embedding_model: str) -> str:
    """Changes with anything that would change the stored chunks or vectors."""
    parts = [
        document.title,
        document.text,
        CHUNK_SIZE,
        CHUNK_OVERLAP,
        embedding_model,
        EMBEDDING_DIMENSIONS,
    ]
    return hashlib.sha256(json.dumps(parts).encode()).hexdigest()
