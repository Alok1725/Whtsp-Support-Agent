"""Load the college documents into the database. Run again whenever they change.

    python -m scripts.ingest
    python -m scripts.ingest --reviewed    # after reading the sentences it stopped at

Stops at sentences that speak to an AI or contain a contact: the bot tells everybody what
is in a document, so a person must have read them. Costs one embedding per changed chunk;
unchanged documents cost nothing.
"""

import argparse
import asyncio
import sys
from pathlib import Path

from sqlalchemy.ext.asyncio import async_sessionmaker

from app.core.config import Settings
from app.database.engine import create_database_engine
from app.llm.base import LLMError
from app.main import create_llm
from app.rag.documents import load_documents
from app.rag.ingestion import ingest
from app.rag.screening import screen

DOCUMENTS = Path(__file__).resolve().parents[1] / "data" / "college_docs"


async def run(*, reviewed: bool = False) -> int:
    settings = Settings()
    llm = create_llm(settings)
    if llm is None or settings.database_url is None:
        print("Set GEMINI_API_KEY and POSTGRES_PASSWORD in .env first.", file=sys.stderr)
        return 1
    engine = create_database_engine(settings.database_url)
    try:
        documents = load_documents(DOCUMENTS)
        if warnings := [warning for document in documents for warning in screen(document)]:
            print("Read these sentences:", *warnings, sep="\n  ", file=sys.stderr)
            if not reviewed:
                print("Nothing was changed. If they are right, add --reviewed.", file=sys.stderr)
                return 1
        report = await ingest(async_sessionmaker(engine, expire_on_commit=False), llm, documents)
    except LLMError as error:
        print(f"{error} Nothing was changed.", file=sys.stderr)
        return 1
    finally:
        await llm.close()
        await engine.dispose()
    for name in ("added", "updated", "unchanged", "removed"):
        print(f"{name:<10}{', '.join(getattr(report, name)) or '-'}")
    print(f"{'embedded':<10}{report.embedded_chunks} chunks")
    return 0


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description="Load the college documents.")
    parser.add_argument("--reviewed", action="store_true", help="a person has read the warnings")
    sys.exit(asyncio.run(run(reviewed=parser.parse_args().reviewed)))
