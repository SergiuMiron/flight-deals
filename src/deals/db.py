"""SQLite engine and session helpers."""

from __future__ import annotations

from collections.abc import Iterator
from contextlib import contextmanager

from sqlalchemy import Engine
from sqlalchemy.pool import StaticPool
from sqlmodel import Session, SQLModel, create_engine

from deals import models  # noqa: F401  (registers tables)

_engines: dict[str, Engine] = {}


def get_engine(db_path: str) -> Engine:
    """One engine per path. Use ':memory:' in tests."""
    if db_path not in _engines:
        args = {"connect_args": {"check_same_thread": False}}
        if db_path == ":memory:":
            _engines[db_path] = create_engine("sqlite://", poolclass=StaticPool, **args)
        else:
            _engines[db_path] = create_engine(f"sqlite:///{db_path}", **args)
    return _engines[db_path]


def init_db(engine: Engine) -> None:
    SQLModel.metadata.create_all(engine)


@contextmanager
def session_scope(engine: Engine) -> Iterator[Session]:
    with Session(engine) as session:
        yield session
        session.commit()
