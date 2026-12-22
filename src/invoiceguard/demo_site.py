"""The public demo: made-up people, and a private copy of the data for each visitor.

A shared demo database would let one visitor's clicks, or typed reasons, show up for
the next. So the demo keeps one prepared database and gives every visitor a copy of
it, named by a random cookie. Copies are throwaway: only the newest few are kept, and
all go when the server stops. No password exists here, and nothing real is behind it.
"""

import re
import secrets
import shutil
from collections import OrderedDict
from pathlib import Path
from threading import Lock

from sqlalchemy import Engine
from sqlalchemy.orm import Session, sessionmaker

from invoiceguard.auth import Role
from invoiceguard.db.session import make_engine, make_session_factory

DEMO_PEOPLE: tuple[tuple[str, Role], ...] = (
    ("Asha Rao", Role.APPROVER),
    ("Vikram Shah", Role.APPROVER),
    ("Neha Iyer", Role.VIEWER),
)
MAX_COPIES = 100
_ID = re.compile(r"[0-9a-f]{32}")


class DemoSite:
    def __init__(self, seed: Path, copies: Path, limit: int = MAX_COPIES):
        self.seed, self.copies, self.limit = seed, copies, limit
        self._open: OrderedDict[str, tuple[Engine, sessionmaker[Session]]] = OrderedDict()
        self._lock = Lock()
        copies.mkdir(parents=True, exist_ok=True)

    def find(self, sandbox_id: str | None) -> sessionmaker[Session] | None:
        """The visitor's copy, or None if they have none (or it was cleared away)."""
        with self._lock:
            found = self._open.get(sandbox_id or "")
            if found is None or sandbox_id is None:
                return None
            self._open.move_to_end(sandbox_id)
            return found[1]

    def open(self, sandbox_id: str | None) -> tuple[str, sessionmaker[Session]]:
        """The visitor's copy, made now if needed. The id is always one we made."""
        found = self.find(sandbox_id)
        if found is not None and sandbox_id is not None:
            return sandbox_id, found
        new_id = secrets.token_hex(16)
        path = self._path(new_id)
        shutil.copyfile(self.seed, path)
        engine = make_engine(f"sqlite:///{path.as_posix()}")
        factory = make_session_factory(engine)
        with self._lock:
            self._open[new_id] = (engine, factory)
            while len(self._open) > self.limit:
                self._drop(next(iter(self._open)))
        return new_id, factory

    def _path(self, sandbox_id: str) -> Path:
        assert _ID.fullmatch(sandbox_id)
        return self.copies / f"{sandbox_id}.db"

    def _drop(self, sandbox_id: str) -> None:
        engine, _ = self._open.pop(sandbox_id)
        engine.dispose()
        try:
            self._path(sandbox_id).unlink(missing_ok=True)
        except PermissionError:  # Windows: a request is still reading it; the folder goes later
            return

    def close(self) -> None:
        with self._lock:
            for sandbox_id in list(self._open):
                self._drop(sandbox_id)
