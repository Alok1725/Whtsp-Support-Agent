"""The real containers, with an empty database of their own and no keys.

    python -m pytest -m docker

Uses its own project name, ports and volume, so the bot and its data aren't touched.
"""

import json
import os
import subprocess
import time
import urllib.request
from pathlib import Path

import pytest
from cryptography.fernet import Fernet

from scripts import backup, restore

ROOT = Path(__file__).resolve().parents[2]
PROJECT = "support-agent-test"
PORT = "8765"

pytestmark = [pytest.mark.docker, pytest.mark.integration]


def compose(*arguments: str, check: bool = True, **variables: str) -> subprocess.CompletedProcess:
    # The template instead of .env: no real key, so nothing reaches Telegram or Gemini.
    result = subprocess.run(
        ["docker", "compose", "-p", PROJECT, "--env-file", ".env.example", *arguments],
        cwd=ROOT, capture_output=True, encoding="utf-8", errors="replace", timeout=600,
        env=os.environ | {"POSTGRES_PASSWORD": "only-for-tests",
                          "POSTGRES_APP_PASSWORD": "only-for-the-bot", "POSTGRES_PORT": "5765",
                          "APP_PORT": PORT} | variables,
    )
    assert not check or result.returncode == 0, result.stderr[-2000:]
    return result


def run(*command: str) -> str:
    return compose("exec", "-T", "app", *command).stdout.strip()


def state(service: str) -> dict:
    container = compose("ps", "-aq", service).stdout.strip()
    inspected = subprocess.run(["docker", "inspect", container], capture_output=True, encoding="utf-8")
    [details] = json.loads(inspected.stdout)
    return details["State"] | {"RestartCount": details["RestartCount"]}


def sql(statement: str) -> str:
    return compose("exec", "-T", "db", "psql", "-U", "support", "-Atc", statement).stdout.strip()


def ready() -> bool:
    try:
        with urllib.request.urlopen(f"http://127.0.0.1:{PORT}/ready", timeout=3) as response:
            return json.load(response)["database"] == "ok"
    except OSError:
        return False


def wait_until(condition, seconds: float = 30) -> None:
    end = time.monotonic() + seconds
    while not condition():
        assert time.monotonic() < end, "waited too long"
        time.sleep(0.5)


@pytest.fixture(scope="module", autouse=True)
def stack():
    compose("down", "-v")
    compose("up", "-d", "--build", "--wait")
    yield
    compose("down", "-v")


def test_one_command_starts_an_empty_database_and_the_bot() -> None:
    assert ready()
    assert state("migrate")["ExitCode"] == 0
    newest = sorted(path.name[:4] for path in (ROOT / "migrations/versions").glob("[0-9]*.py"))[-1]
    assert sql("SELECT version_num FROM alembic_version") == newest


@pytest.mark.security
def test_the_image_holds_no_secrets_notes_or_tests() -> None:
    assert set(run("ls", "-A").split()) == {"alembic.ini", "app", "data", "migrations", "requirements.lock", "scripts"}


@pytest.mark.security
def test_the_bot_is_not_root_and_cannot_change_its_files() -> None:
    assert run("id", "-u") != "0"
    assert compose("exec", "-T", "app", "touch", "app/new", check=False).returncode != 0
    # Not even without the read-only file system.
    assert run("sh", "-c", "find . -writable | wc -l") == "0"


def test_the_documents_can_be_loaded_from_the_container() -> None:
    result = compose("run", "--rm", "-T", "ingest", check=False)
    assert "Set GEMINI_API_KEY" in result.stderr  # It starts; without a key it stops there.


@pytest.mark.security
def test_the_bot_cannot_take_over_the_database() -> None:
    environment = run("env")
    assert "only-for-the-bot" in environment and "only-for-tests" not in environment
    connections = sql("SELECT DISTINCT usename FROM pg_stat_activity WHERE client_addr IS NOT NULL")
    assert connections == "support_app"


def test_a_new_password_works_after_a_restart() -> None:
    compose("up", "-d", "--wait", POSTGRES_APP_PASSWORD="changed'\"$x")
    assert ready()
    compose("up", "-d", "--wait")
    assert ready()


def test_a_backup_can_be_restored(monkeypatch, tmp_path) -> None:
    """With the real pg_dump and pg_restore, through the commands the user runs."""
    environment = {"COMPOSE_PROJECT_NAME": PROJECT, "COMPOSE_ENV_FILES": ".env.example",
                   "POSTGRES_PASSWORD": "only-for-tests", "POSTGRES_APP_PASSWORD": "only-for-the-bot",
                   "BACKUP_KEY": Fernet.generate_key().decode()}
    for name, value in environment.items():
        monkeypatch.setenv(name, value)
    sql("INSERT INTO documents (source_key, title, content_hash) VALUES ('d', 'Ünïcode title', 'h')")
    path = backup.run(tmp_path)
    assert b"title" not in path.read_bytes()
    before = sql("SELECT * FROM documents")
    # Practice: the numbers of rows agree, and nothing is left behind.
    assert all(restored == now for restored, now in restore.run(path).values())
    assert sql("SELECT count(*) FROM pg_database WHERE datname LIKE '%restored%'") == "0"
    # For real: into a new database, the old one stays as it is.
    sql("DELETE FROM documents")
    assert restore.run(path, keep=True)["documents"] == (1, 0)
    kept = compose("exec", "-T", "db", "psql", "-U", "support", "-d", "support_restored", "-Atc",
                   "SELECT * FROM documents").stdout.strip()
    assert kept == before
    with pytest.raises(SystemExit, match="exists"):
        restore.run(path, keep=True)
    # The bot works with it and has the same rights.
    compose("up", "-d", "--wait", POSTGRES_DB="support_restored")
    assert ready()
    compose("up", "-d", "--wait")


def test_a_crash_is_repaired() -> None:
    # `docker kill` counts as a stop by the user, and Linux protects process 1 from signals
    # sent inside the container. So it is killed from outside, by a container that may.
    pid = str(state("app")["Pid"])
    subprocess.run(["docker", "run", "--rm", "--privileged", "--pid=host", "--user=0",
                    "whatsapp-support-agent", "sh", "-c", f"kill -9 {pid}"], check=True)
    wait_until(lambda: state("app")["RestartCount"] == 1 and ready())


def test_stopping_is_clean_and_keeps_the_data() -> None:
    sql("CREATE TABLE kept AS SELECT 42 AS answer")
    started = time.monotonic()
    compose("stop", "app")
    assert time.monotonic() - started < 10
    assert state("app")["ExitCode"] == 0
    assert '"application_stopped"' in compose("logs", "app").stdout
    compose("down")
    compose("up", "-d", "--wait")
    assert ready() and sql("SELECT answer FROM kept") == "42"


def test_the_bot_stays_off_if_a_migration_fails() -> None:
    compose("rm", "-sf", "app", "migrate")
    sql("UPDATE alembic_version SET version_num = 'unknown'")
    assert compose("up", "-d", "--wait", check=False).returncode != 0
    assert state("migrate")["ExitCode"] != 0
    assert state("app")["Status"] == "created"
