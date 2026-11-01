"""Run Alembic migrations from code (used by the CLI and tests)."""

from pathlib import Path

from alembic import command
from alembic.config import Config

from invoiceguard.settings import EnvSettings

MIGRATIONS_DIR = Path(__file__).resolve().parent / "migrations"


def alembic_config(db_url: str) -> Config:
    config = Config()
    config.set_main_option("script_location", str(MIGRATIONS_DIR))
    config.set_main_option("sqlalchemy.url", db_url)
    return config


def upgrade_to_head(db_url: str | None = None) -> str:
    url = db_url or EnvSettings().database_url
    command.upgrade(alembic_config(url), "head")
    return url
