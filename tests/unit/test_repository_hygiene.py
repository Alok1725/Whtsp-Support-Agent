"""Guard tests for repository and environment hygiene.

These protect against regressions that would leak secrets (e.g. someone
editing .gitignore so that .env becomes trackable) or run on an unsupported
Python version. They ask git itself rather than string-matching .gitignore,
so they test the real behavior, including negation rules like !.env.example.
"""

import subprocess
import sys
from pathlib import Path

import pytest

PROJECT_ROOT = Path(__file__).resolve().parents[2]


def is_git_ignored(relative_path: str) -> bool:
    """Return True if git would ignore the given path in this repository.

    `git check-ignore -q` exits with 0 when the path is ignored, 1 when it is
    not, and 128 on a fatal error (e.g. not inside a git repository).
    """
    result = subprocess.run(
        ["git", "check-ignore", "-q", relative_path],
        cwd=PROJECT_ROOT,
        capture_output=True,
    )
    if result.returncode == 128:
        pytest.fail(f"git check-ignore failed: {result.stderr.decode().strip()}")
    return result.returncode == 0


@pytest.mark.unit
def test_python_version_is_supported() -> None:
    assert sys.version_info >= (3, 11), "Project requires Python 3.11+"


@pytest.mark.unit
@pytest.mark.security
@pytest.mark.parametrize("secret_file", [".env", ".env.local", ".env.production"])
def test_env_files_with_secrets_are_ignored(secret_file: str) -> None:
    assert is_git_ignored(secret_file), f"{secret_file} must never be committed"


@pytest.mark.unit
def test_env_example_template_is_tracked() -> None:
    # The template documents required variables, so it must stay committable.
    assert not is_git_ignored(".env.example")


@pytest.mark.unit
def test_virtual_environment_is_ignored() -> None:
    assert is_git_ignored(".venv/")


@pytest.mark.unit
@pytest.mark.parametrize(
    "private_file",
    [
        "CLAUDE.md",
        "docs/PROJECT_BRIEF.md",
        "docs/GLOSSARY.md",
        "docs/learning/any-note.md",
        "docs/pdf/any-notes.pdf",
    ],
)
def test_personal_notes_stay_local(private_file: str) -> None:
    # `git check-ignore` also reports False for a file that is already tracked,
    # so this fails if a note is ever force-added.
    assert is_git_ignored(private_file), f"{private_file} must not be committed"
