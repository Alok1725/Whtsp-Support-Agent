"""Save an encrypted copy of the database, then delete copies older than 7 days.

    python -m scripts.backup

Runs on the computer, not in a container, and needs the running database container. The key
is BACKUP_KEY in .env. Keep a second copy of it somewhere else: without it, nobody can open
a backup. Try it out with scripts.restore.
"""

import re
import subprocess
from datetime import UTC, datetime, timedelta
from pathlib import Path

from cryptography.fernet import Fernet
from pydantic import SecretStr
from pydantic_settings import BaseSettings, SettingsConfigDict

ROOT = Path(__file__).resolve().parents[1]
FOLDER = ROOT / ".cache" / "backups"
KEEP = timedelta(days=7)  # /privacy tells the users.
_TIME = "%Y%m%d-%H%M%S"
_NAME = re.compile(r"support-(\d{8}-\d{6})\.dump\.enc")


class BackupSettings(BaseSettings):
    """Not part of the bot's settings: the bot must not get this key."""

    model_config = SettingsConfigDict(env_file=".env", extra="ignore", hide_input_in_errors=True)
    backup_key: SecretStr | None = None


def cipher() -> Fernet:
    key = BackupSettings().backup_key
    try:
        return Fernet(key.get_secret_value() if key else "")
    except ValueError:
        raise SystemExit(
            "BACKUP_KEY in .env is missing or not a proper key. .env.example shows how to make one."
        ) from None


def in_database(script: str, *, given: bytes | None = None) -> bytes:
    """Run a shell command in the database container; return its output."""
    result = subprocess.run(
        ["docker", "compose", "exec", "-T", "db", "sh", "-c", script],
        cwd=ROOT, input=given, capture_output=True,
    )
    if result.returncode != 0:
        # The first line only: the next ones may quote a row, so a user's message.
        reason = result.stderr.decode(errors="replace").strip().splitlines()[:1]
        raise SystemExit(f"Failed in the database container: {' '.join(reason)}")
    return result.stdout


def file_name(time: datetime) -> str:
    return f"support-{time.strftime(_TIME)}.dump.enc"


def saved(folder: Path) -> dict[Path, datetime]:
    """Our own backups and their times. Ignores every other file."""
    found = {}
    for path in folder.glob("support-*.dump.enc"):
        if match := _NAME.fullmatch(path.name):
            found[path] = datetime.strptime(match[1], _TIME).replace(tzinfo=UTC)
    return found


def run(folder: Path = FOLDER, *, now: datetime | None = None) -> Path:
    now = now or datetime.now(UTC)
    fernet = cipher()  # First, so that nothing starts without a key.
    # The whole database fits in memory, so no unencrypted file is ever written.
    dump = in_database('exec pg_dump -U "$POSTGRES_USER" -d "$POSTGRES_DB" --format=custom')
    if not dump.startswith(b"PGDMP"):
        raise SystemExit("pg_dump returned no backup. Nothing was saved or deleted.")
    folder.mkdir(parents=True, exist_ok=True)
    path = folder / file_name(now)
    unfinished = path.with_suffix(".part")
    unfinished.write_bytes(fernet.encrypt(dump))
    unfinished.replace(path)  # Under its name, a backup is always complete.
    # Only now: a failed backup must not cost an old one.
    for old, time in saved(folder).items():
        if now - time > KEEP:
            old.unlink()
    return path


if __name__ == "__main__":
    written = run()
    print(f"Saved {written} ({written.stat().st_size / 1024:.0f} KB).")
    print(f"Now {len(saved(FOLDER))} backups. Test it with: python -m scripts.restore")
