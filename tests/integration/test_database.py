"""The schema, its rules and vector search, against a real PostgreSQL + pgvector."""

import pytest
from alembic import command
from fastapi.testclient import TestClient
from sqlalchemy import func, select, text
from sqlalchemy.exc import DBAPIError, IntegrityError

from app.database.models import EMBEDDING_DIMENSIONS, Chunk, Document
from app.main import create_app

pytestmark = pytest.mark.integration


def unit_vector(position: int) -> list[float]:
    vector = [0.0] * EMBEDDING_DIMENSIONS
    vector[position] = 1.0
    return vector


def make_chunk(index: int, content: str, position: int) -> Chunk:
    return Chunk(chunk_index=index, content=content, embedding=unit_vector(position),
                 embedding_model="test-model")


def make_document(*chunks: Chunk, title: str = "Hostel Rules") -> Document:
    return Document(source_key="hostel_rules", title=title, content_hash="h", chunks=list(chunks))


@pytest.mark.anyio
async def test_pgvector_is_installed(session) -> None:
    version = await session.scalar(text("SELECT extversion FROM pg_extension WHERE extname = 'vector'"))
    assert version is not None


@pytest.mark.anyio
async def test_nearest_chunk_comes_first_by_cosine_distance(session) -> None:
    session.add(make_document(make_chunk(0, "gates close at ten", 0), make_chunk(1, "mess timings", 1)))
    await session.flush()
    query = [0.0] * EMBEDDING_DIMENSIONS
    query[0], query[1] = 0.9, 0.1
    distance = Chunk.embedding.cosine_distance(query)
    rows = (await session.execute(select(Chunk.content, distance).order_by(distance))).all()
    assert [content for content, _ in rows] == ["gates close at ten", "mess timings"]
    assert rows[0][1] == pytest.approx(1 - 0.9 / (0.82 ** 0.5), abs=1e-6)


@pytest.mark.anyio
async def test_a_chunk_position_cannot_be_used_twice(session) -> None:
    session.add(make_document(make_chunk(0, "a", 0), make_chunk(0, "b", 1)))
    with pytest.raises(IntegrityError):
        await session.flush()


@pytest.mark.anyio
async def test_a_chunk_cannot_point_to_a_missing_document(session) -> None:
    chunk = make_chunk(0, "orphan", 0)
    chunk.document_id = 999_999
    session.add(chunk)
    with pytest.raises(IntegrityError):
        await session.flush()


@pytest.mark.anyio
async def test_deleting_a_document_removes_its_chunks(session) -> None:
    session.add(make_document(make_chunk(0, "a", 0)))
    await session.flush()
    await session.execute(text("DELETE FROM documents"))
    assert await session.scalar(select(func.count()).select_from(Chunk)) == 0


@pytest.mark.anyio
async def test_a_vector_of_the_wrong_size_is_rejected(session) -> None:
    chunk = make_chunk(0, "short", 0)
    chunk.embedding = [1.0, 0.0, 0.0]
    session.add(make_document(chunk))
    with pytest.raises(DBAPIError):
        await session.flush()


@pytest.mark.security
@pytest.mark.anyio
async def test_sql_in_a_value_is_stored_as_plain_text(session) -> None:
    hostile = "x'); DROP TABLE documents; --"
    session.add(make_document(title=hostile))
    await session.flush()
    assert await session.scalar(select(Document.title)) == hostile


def test_migrations_match_the_models(alembic_config) -> None:
    command.check(alembic_config)  # Raises if a model change has no migration.


def test_migrations_can_be_undone_and_reapplied(alembic_config) -> None:
    command.downgrade(alembic_config, "base")
    command.upgrade(alembic_config, "head")
    command.check(alembic_config)


def test_ready_endpoint_reaches_the_real_database(alembic_config, test_settings, restore_logging) -> None:
    with TestClient(create_app(test_settings)) as client:
        first, second = client.get("/ready"), client.get("/ready")
    assert first.status_code == second.status_code == 200
