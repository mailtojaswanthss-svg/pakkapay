from pathlib import Path

import pytest
from alembic import command
from alembic.autogenerate import compare_metadata
from alembic.migration import MigrationContext
from sqlalchemy import create_engine, inspect, text
from sqlalchemy.exc import DatabaseError

from invoiceguard.db.audit import append_event, verify_chain
from invoiceguard.db.migrate import alembic_config, upgrade_to_head
from invoiceguard.db.models import Base
from invoiceguard.db.session import make_engine, make_session_factory


@pytest.fixture
def db_url(tmp_path: Path) -> str:
    url = f"sqlite:///{(tmp_path / 'migrated.db').as_posix()}"
    upgrade_to_head(url)
    return url


def test_migrations_match_the_models(db_url: str) -> None:
    with create_engine(db_url).connect() as conn:
        context = MigrationContext.configure(conn, opts={"compare_type": True})
        assert compare_metadata(context, Base.metadata) == []


def test_migrated_audit_log_is_append_only(db_url: str) -> None:
    with make_session_factory(make_engine(db_url))() as session:
        append_event(session, "system", "migrated", {}, {})
        session.commit()
        with pytest.raises(DatabaseError, match="append-only"):
            session.execute(text("DELETE FROM audit_log"))
        session.rollback()
        assert verify_chain(session).ok


def test_downgrade_removes_all_tables(db_url: str) -> None:
    command.downgrade(alembic_config(db_url), "base")
    assert set(inspect(create_engine(db_url)).get_table_names()) <= {"alembic_version"}
