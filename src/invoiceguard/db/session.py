"""Engine and session helpers."""

import os

from sqlalchemy import Engine, create_engine, event
from sqlalchemy.orm import Session, sessionmaker

from invoiceguard.db.models import Base

DEFAULT_URL = "sqlite:///invoiceguard.db"


def make_engine(url: str | None = None) -> Engine:
    engine = create_engine(url or os.environ.get("DATABASE_URL", DEFAULT_URL))
    if engine.dialect.name == "sqlite":

        @event.listens_for(engine, "connect")
        def _enable_foreign_keys(dbapi_conn, _record):  # type: ignore[no-untyped-def]
            dbapi_conn.execute("PRAGMA foreign_keys = ON")

    return engine


def init_db(engine: Engine) -> None:
    Base.metadata.create_all(engine)


def make_session_factory(engine: Engine) -> sessionmaker[Session]:
    return sessionmaker(engine, expire_on_commit=False)
