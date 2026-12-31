"""The lock files fit the lists that people edit."""

import re
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[2]

pytestmark = [pytest.mark.unit, pytest.mark.security]


def locked(name: str) -> dict[str, str]:
    lines = (ROOT / name).read_text(encoding="utf-8").replace("\\\n", " ").splitlines()
    packages = [line for line in lines if line.strip() and not line.lstrip().startswith("#")]
    versions = {}
    for package in packages:
        match = re.match(r"([\w.-]+)(?:\[[\w,]+\])?==(\S+) .*--hash=sha256:[0-9a-f]{64}", package)
        assert match, package  # An exact version and a hash, without exception.
        versions[match[1].lower()] = match[2]
    return versions


def wanted(name: str) -> dict[str, str]:
    lines = (ROOT / name).read_text(encoding="utf-8")
    return {n.lower(): v for n, v in re.findall(r"^([\w.-]+)(?:\[\w+\])?==(\S+)", lines, re.M)}


@pytest.mark.parametrize("name", ["requirements", "requirements-dev"])
def test_the_lock_holds_what_we_asked_for(name: str) -> None:
    asked = wanted(f"{name}.txt")
    assert asked and asked.items() <= locked(f"{name}.lock").items()


def test_development_and_the_bot_use_the_same_versions() -> None:
    assert locked("requirements.lock").items() <= locked("requirements-dev.lock").items()


def test_the_image_installs_only_what_is_locked() -> None:
    installs = re.findall(r"^RUN pip install.*$", (ROOT / "Dockerfile").read_text(encoding="utf-8"), re.M)
    assert len(installs) == 1
    assert "--require-hashes" in installs[0] and installs[0].endswith("-r requirements.lock")
