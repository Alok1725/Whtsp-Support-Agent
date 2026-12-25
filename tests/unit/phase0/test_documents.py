"""Unit tests for phase0.documents."""

import pytest

from phase0.documents import load_documents


@pytest.mark.unit
def test_loads_markdown_files_sorted_with_title_and_id(tmp_path) -> None:
    (tmp_path / "b_rules.md").write_text("# Hostel Rules\n\nGates close.", "utf-8")
    (tmp_path / "a_fees.md").write_text("# Fees\n\nRs. 100 – due", "utf-8")
    (tmp_path / "ignore.txt").write_text("not markdown", "utf-8")

    documents = load_documents(tmp_path)

    # Sorted order makes chunk numbering identical on every machine.
    assert [d.doc_id for d in documents] == ["a_fees", "b_rules"]
    assert documents[1].title == "Hostel Rules"
    assert documents[0].text == "Rs. 100 – due"  # heading removed, UTF-8 intact


@pytest.mark.unit
def test_title_falls_back_to_file_name(tmp_path) -> None:
    (tmp_path / "exam_rules.md").write_text("No heading here.", "utf-8")

    document = load_documents(tmp_path)[0]

    assert document.title == "exam rules"
    assert document.text == "No heading here."


@pytest.mark.unit
def test_missing_or_empty_folder_raises(tmp_path) -> None:
    # An empty knowledge base must fail loudly, not answer from nothing.
    with pytest.raises(FileNotFoundError):
        load_documents(tmp_path / "nope")
    with pytest.raises(FileNotFoundError):
        load_documents(tmp_path)


@pytest.mark.unit
def test_document_without_body_raises(tmp_path) -> None:
    (tmp_path / "empty.md").write_text("# Only a title\n", "utf-8")

    with pytest.raises(ValueError, match="empty.md"):
        load_documents(tmp_path)
