from datetime import datetime, timezone
from typing import Callable

from sqlalchemy import MetaData, create_engine, event
from sqlalchemy.orm import DeclarativeBase, Session, sessionmaker

from .config import config


class Base(DeclarativeBase):
    # Named constraints let migrations alter them on every engine, SQLite included.
    metadata = MetaData(naming_convention={
        "ix": "ix_%(column_0_label)s",
        "uq": "uq_%(table_name)s_%(column_0_name)s",
        "fk": "fk_%(table_name)s_%(column_0_name)s_%(referred_table_name)s",
        "pk": "pk_%(table_name)s",
    })


def make_engine(url: str):
    if url.startswith("sqlite"):
        engine = create_engine(url, connect_args={"check_same_thread": False, "timeout": 30})

        @event.listens_for(engine, "connect")
        def _pragmas(conn, _):
            conn.execute("PRAGMA journal_mode=WAL")
            conn.execute("PRAGMA foreign_keys=ON")
        return engine
    # MySQL defaults to REPEATABLE READ; PostgreSQL already uses READ COMMITTED. Same behaviour everywhere.
    return create_engine(url, isolation_level="READ COMMITTED", pool_pre_ping=True, pool_size=20, max_overflow=20, pool_recycle=1800)


if config.db_url.startswith("sqlite"):
    config.path("x")
engine = make_engine(config.db_url)
SessionLocal = sessionmaker(engine, expire_on_commit=False)


def now() -> datetime:
    """Naive UTC, whole seconds: stored identically by SQLite, PostgreSQL and MySQL."""
    return datetime.now(timezone.utc).replace(tzinfo=None, microsecond=0)


def after_commit(db: Session, fn: Callable[[], None]) -> None:
    """Run fn once the transaction is durable (wake agents, send alerts). fn must not use db."""
    db.info.setdefault("after_commit", []).append(fn)


@event.listens_for(SessionLocal, "after_commit")
def _run_after_commit(db: Session) -> None:
    for fn in db.info.pop("after_commit", []):
        fn()


@event.listens_for(SessionLocal, "after_rollback")
def _drop_after_commit(db: Session) -> None:
    db.info.pop("after_commit", None)


def get_db():
    with SessionLocal() as db:
        yield db


def as_dict(row, *exclude: str) -> dict:
    out = {}
    for col in row.__table__.columns:
        if col.key in exclude:
            continue
        v = getattr(row, col.key)
        out[col.key] = v.isoformat() + "Z" if isinstance(v, datetime) else v
    return out
