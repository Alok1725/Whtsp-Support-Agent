"""RAG step 1: load source documents from disk."""

from dataclasses import dataclass
from pathlib import Path


@dataclass(frozen=True)
class Document:
    """One source file: `doc_id` is the file name without its extension."""

    doc_id: str
    title: str
    text: str


def _parse_markdown(path: Path) -> Document:
    """Use a leading '# Heading' as the title; otherwise use the file name."""
    text = path.read_text(encoding="utf-8").strip()
    title = path.stem.replace("_", " ")
    if text.startswith("# "):
        heading, _, text = text.partition("\n")
        title = heading.removeprefix("# ").strip()
    text = text.strip()
    if not text:
        raise ValueError(f"Document {path.name} has no body text.")
    return Document(doc_id=path.stem, title=title, text=text)


def load_documents(folder: Path) -> list[Document]:
    """Load every .md file in `folder`, sorted by name so runs are repeatable."""
    paths = sorted(Path(folder).glob("*.md"))
    if not paths:
        raise FileNotFoundError(f"No .md documents found in {folder}")
    return [_parse_markdown(path) for path in paths]
