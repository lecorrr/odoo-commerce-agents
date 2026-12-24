"""Bring the database to the version that this code needs."""

from importlib.resources import files

from alembic import command
from alembic.config import Config
from alembic.runtime.migration import MigrationContext
from alembic.script import ScriptDirectory
from sqlalchemy import create_engine, pool

from commerce_hub.errors import ConfigError


def _config(url: str) -> Config:
    config = Config()
    config.set_main_option("script_location", str(files("commerce_hub.store") / "migrations"))
    config.set_main_option("path_separator", "os")
    config.set_main_option("sqlalchemy.url", _for_alchemy(url).replace("%", "%%"))
    return config


def _for_alchemy(url: str) -> str:
    return url.replace("postgresql://", "postgresql+psycopg://", 1)


def upgrade(url: str, revision: str = "head") -> None:
    _refuse_a_newer_database(url)
    command.upgrade(_config(url), revision)


def downgrade(url: str, revision: str) -> None:
    _refuse_a_newer_database(url)
    command.downgrade(_config(url), revision)


def newest() -> str | None:
    return ScriptDirectory.from_config(_config("")).get_current_head()


def pending(url: str) -> bool:
    """Whether the database is not the one that this code was written for."""
    return _current(url) != newest()


def _current(url: str) -> str | None:
    engine = create_engine(_for_alchemy(url), poolclass=pool.NullPool)
    try:
        with engine.connect() as connection:
            return MigrationContext.configure(connection).get_current_revision()
    finally:
        engine.dispose()


def _refuse_a_newer_database(url: str) -> None:
    revision = _current(url)
    known = ScriptDirectory.from_config(_config(url)).walk_revisions()
    if revision and revision not in {script.revision for script in known}:
        raise ConfigError(
            "a newer version of the program has changed the database, and this one does not know"
            f" how to undo that (revision {revision}). Go on with the newer version, or restore the"
            " backup from before the upgrade: docs/runbooks/upgrade.md"
        )
