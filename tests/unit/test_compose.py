"""What docker-compose.yml, the Dockerfile and .dockerignore promise. Starts nothing."""

import json
import os
import re
import shutil
import subprocess
from pathlib import Path

import pytest

from app.core.config import Settings

ROOT = Path(__file__).resolve().parents[2]
JUDGE_KEYS = {"GROQ_API_KEY", "CLOUDFLARE_API_TOKEN", "CLOUDFLARE_ACCOUNT_ID", "NVIDIA_API_KEY"}
SETTINGS = {name.upper() for name in Settings.model_fields} - {"APP_NAME"}
DATABASE = {name for name in SETTINGS if name.startswith("POSTGRES_")}

pytestmark = [
    pytest.mark.unit,
    pytest.mark.skipif(shutil.which("docker") is None, reason="Docker is not installed"),
]


@pytest.fixture(scope="module")
def services() -> dict:
    # Every variable has a value, so that one passed on by mistake shows up. The
    # template takes the place of the real .env.
    given = {name: f"value-of-{name}" for name in SETTINGS | JUDGE_KEYS}
    given |= {"POSTGRES_PORT": "5999"}
    result = subprocess.run(
        ["docker", "compose", "--env-file", ".env.example", "config", "--format", "json"],
        cwd=ROOT, env=os.environ | given, capture_output=True, encoding="utf-8",
    )
    assert result.returncode == 0, result.stderr
    return json.loads(result.stdout)["services"]


def test_the_bot_gets_every_setting_and_finds_the_database(services) -> None:
    environment = services["app"]["environment"]
    assert set(environment) == SETTINGS
    own = {"POSTGRES_HOST": "db", "POSTGRES_PORT": "5432"}  # The published port is for this computer.
    assert environment == {name: f"value-of-{name}" for name in SETTINGS} | own


@pytest.mark.security
def test_no_container_gets_a_secret_that_it_does_not_need(services) -> None:
    assert not JUDGE_KEYS & set(services["app"]["environment"])
    assert set(services["migrate"]["environment"]) == DATABASE
    assert set(services["db"]["environment"]) <= DATABASE


def test_the_order_is_database_then_migration_then_bot(services) -> None:
    assert services["migrate"]["depends_on"]["db"]["condition"] == "service_healthy"
    assert services["app"]["depends_on"]["migrate"]["condition"] == "service_completed_successfully"
    assert services["migrate"]["image"] == services["app"]["image"]


@pytest.mark.security
def test_only_this_computer_can_reach_the_containers(services) -> None:
    ports = [port for service in services.values() for port in service.get("ports", [])]
    assert len(ports) == 2 and {port["host_ip"] for port in ports} == {"127.0.0.1"}


@pytest.mark.security
@pytest.mark.parametrize("name", ["app", "migrate"])
def test_our_containers_have_few_rights(services, name: str) -> None:
    service = services[name]
    assert service["read_only"] is True and service["cap_drop"] == ["ALL"]
    assert service["security_opt"] == ["no-new-privileges:true"]


def test_the_bot_restarts_after_a_crash_only(services) -> None:
    # "always" and "unless-stopped" would also start it with Docker, unnoticed.
    assert services["app"]["restart"].startswith("on-failure")
    assert services["migrate"].get("restart", "no") == "no"


@pytest.mark.security
def test_the_image_gets_only_what_is_listed() -> None:
    rules = [line for line in (ROOT / ".dockerignore").read_text(encoding="utf-8").splitlines()
             if line and not line.startswith("#")]
    assert rules[0] == "*"
    allowed = {rule for rule in rules if rule.startswith("!")}
    assert allowed == {"!requirements.txt", "!alembic.ini", "!app", "!migrations", "!scripts", "!data"}


def test_the_base_image_is_pinned() -> None:
    dockerfile = (ROOT / "Dockerfile").read_text(encoding="utf-8")
    assert re.search(r"^FROM python:3\.12\.\d+-slim\S*@sha256:[0-9a-f]{64}$", dockerfile, re.M)
