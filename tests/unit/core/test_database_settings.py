"""Building the database URL from settings, without leaking the password."""

import pytest

from app.core.config import Settings
from app.database.engine import create_database_engine
from app.main import create_app

pytestmark = pytest.mark.unit


@pytest.fixture(autouse=True)
def clean_environment(monkeypatch: pytest.MonkeyPatch) -> None:
    for name in ("HOST", "PORT", "DB", "USER", "PASSWORD", "APP_PASSWORD"):
        monkeypatch.delenv(f"POSTGRES_{name}", raising=False)


@pytest.mark.parametrize("password", [None, ""])
def test_no_password_means_no_database(password: str | None) -> None:
    assert Settings(_env_file=None, postgres_password=password).database_url is None


def test_url_uses_the_async_driver_and_local_defaults() -> None:
    url = Settings(_env_file=None, postgres_password="pw").database_url
    assert url.drivername == "postgresql+asyncpg"
    assert (url.host, url.port, url.database, url.username) == ("127.0.0.1", 5432, "support", "support")


def test_special_characters_in_the_password_do_not_break_the_url() -> None:
    url = Settings(_env_file=None, postgres_password="p@ss:w/rd#?").database_url
    assert url.password == "p@ss:w/rd#?"
    assert url.host == "127.0.0.1"


@pytest.mark.security
def test_password_is_not_shown_when_settings_or_url_are_printed() -> None:
    settings = Settings(_env_file=None, postgres_password="super-secret-pw")
    assert "super-secret-pw" not in repr(settings)
    assert "super-secret-pw" not in str(settings.database_url)
    assert "super-secret-pw" not in repr(settings.database_url)


@pytest.mark.security
def test_errors_of_the_database_do_not_repeat_the_values() -> None:
    engine = create_database_engine(Settings(_env_file=None, postgres_password="pw").database_url)
    assert engine.sync_engine.hide_parameters


@pytest.mark.security
def test_the_bot_has_a_user_of_its_own_and_never_falls_back_to_the_owner(restore_logging) -> None:
    both = Settings(_env_file=None, postgres_password="owner", postgres_app_password="bot")
    assert (both.bot_database_url.username, both.bot_database_url.password) == ("support_app", "bot")
    assert both.bot_database_url.database == both.database_url.database
    for blank in (None, "", " "):
        only_owner = Settings(_env_file=None, postgres_password="owner", postgres_app_password=blank)
        assert only_owner.bot_database_url is None
        assert create_app(only_owner).state.engine is None
