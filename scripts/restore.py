"""Restore a backup into a new database. The bot's database is never changed.

    python -m scripts.restore                 # practice: restore the newest, compare, remove it again
    python -m scripts.restore FILE            # the same with another file
    python -m scripts.restore FILE --keep     # for real: keep the restored database

Afterwards, to let the bot use it, set POSTGRES_DB=support_restored in .env and run
`docker compose up -d --wait`. What users deleted after the backup is back in it.
"""

import argparse
from pathlib import Path

from cryptography.fernet import InvalidToken

from app.database.models import Base
from scripts.backup import FOLDER, cipher, in_database, saved

KEPT = "support_restored"
PRACTICE = "support_restored_practice"


def newest(folder: Path = FOLDER) -> Path:
    found = saved(folder)
    if not found:
        raise SystemExit(f"No backup in {folder}. Make one with: python -m scripts.backup")
    return max(found, key=found.__getitem__)


def decrypt(path: Path) -> bytes:
    try:
        return cipher().decrypt(path.read_bytes())
    except InvalidToken:
        # The same error for both, so that an attacker learns nothing.
        raise SystemExit("The key doesn't fit this backup, or the file is damaged.") from None


def run(path: Path, *, keep: bool = False) -> dict[str, tuple[int, int]]:
    """Return for each table the number of rows restored, and in the bot's database now."""
    dump = decrypt(path)
    target = KEPT if keep else PRACTICE
    if not keep:
        _drop(target)  # Left over from a practice that was interrupted.
    # Outside `try`: it refuses if the database exists, which then must not be dropped.
    in_database(f'createdb -U "$POSTGRES_USER" {target}')
    complete = False
    try:
        in_database(
            f'exec pg_restore -U "$POSTGRES_USER" -d {target} --single-transaction --exit-on-error',
            given=dump,
        )
        restored, current = _counts(target), _counts("$POSTGRES_DB")
        complete = True
    finally:
        if not (keep and complete):
            _drop(target)
    return {table: (restored[table], current[table]) for table in restored}


def _drop(database: str) -> None:
    in_database(f'dropdb -U "$POSTGRES_USER" --if-exists --force {database}')


def _query(database: str, statement: str) -> str:
    # Only fixed statements of this file get here, never a value from outside.
    command = f'psql -U "$POSTGRES_USER" -d "{database}" -At -v ON_ERROR_STOP=1 -c "{statement}"'
    return in_database(command).decode().strip()


def _counts(database: str) -> dict[str, int]:
    tables = sorted(Base.metadata.tables)
    numbers = _query(database, "SELECT " + ", ".join(f"(SELECT count(*) FROM {t})" for t in tables))
    return dict(zip(tables, map(int, numbers.split("|")), strict=True))


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description="Restore a backup into a new database.")
    parser.add_argument("file", nargs="?", type=Path, help="default: the newest backup")
    parser.add_argument("--keep", action="store_true", help="keep the restored database")
    given = parser.parse_args()
    file = given.file or newest()
    counts = run(file, keep=given.keep)
    print(f"Restored {file.name}.\n{'table':<20}{'restored':>10}{'now':>10}")
    for name, (old, new) in counts.items():
        print(f"{name:<20}{old:>10}{new:>10}")
    if given.keep:
        print(f"\nKept as {KEPT}. To use it: POSTGRES_DB={KEPT} in .env, then docker compose up -d --wait")
        print("What users deleted after this backup is back in it and must be deleted again.")
    else:
        print("\nThe backup works. The practice database was removed. Rows can differ if messages came since.")
