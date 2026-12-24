"""Versioned schema migrations (Alembic) and copying all data between database engines."""
from datetime import datetime
from pathlib import Path

from alembic import command
from alembic.config import Config as AlembicConfig
from alembic.runtime.migration import MigrationContext
from alembic.script import ScriptDirectory
from sqlalchemy import func, insert, select, text
from sqlalchemy.engine import Engine

from ..config import SERVER_DIR
from ..db import Base


def _cfg(engine: Engine) -> AlembicConfig:
    c = AlembicConfig()
    c.set_main_option("script_location", str(SERVER_DIR / "migrations"))
    c.attributes["engine"] = engine
    return c


def status(engine: Engine) -> dict:
    script = ScriptDirectory.from_config(_cfg(engine))
    with engine.connect() as conn:
        current = MigrationContext.configure(conn).get_current_revision()
    revisions = [r.revision for r in script.walk_revisions()][::-1]
    return {"current": current, "head": script.get_current_head(), "revisions": revisions, "up_to_date": current == script.get_current_head(),
            "newer_than_code": bool(current) and current not in revisions}


def backup(engine: Engine) -> Path | None:
    """SQLite only: a consistent copy next to the database. Other engines have their own dump tools."""
    if engine.dialect.name != "sqlite" or not Path(engine.url.database).exists():
        return None
    folder = Path(engine.url.database).parent / "backups"
    folder.mkdir(exist_ok=True)
    target = folder / f"crosslab-{datetime.now():%Y%m%d-%H%M%S-%f}.db"
    with engine.connect().execution_options(isolation_level="AUTOCOMMIT") as conn:
        conn.execute(text("VACUUM INTO :f"), {"f": str(target)})
    for old in sorted(folder.glob("crosslab-*.db"))[:-10]:
        old.unlink()
    return target


def upgrade(engine: Engine, revision="head") -> Path | None:
    s = status(engine)
    if s["newer_than_code"]:
        raise SystemExit(f"The database is at version {s['current']}, which this copy of CrossLab does not know. Update CrossLab, or restore a backup.")
    saved = backup(engine) if s["current"] and not s["up_to_date"] else None
    command.upgrade(_cfg(engine), revision)
    return saved


def downgrade(engine: Engine, revision: str) -> Path | None:
    saved = backup(engine)
    command.downgrade(_cfg(engine), revision)
    return saved


def copy_all(source: Engine, target: Engine) -> dict[str, int]:
    """Move to another engine: same schema version on both sides, target must be empty, one transaction."""
    if not status(source)["up_to_date"]:
        raise SystemExit("Upgrade the source database first: python -m app.cli db upgrade")
    upgrade(target)
    counts = {}
    with source.connect() as src, target.begin() as dst:
        for t in Base.metadata.sorted_tables:
            if dst.scalar(select(func.count()).select_from(t)):
                raise SystemExit(f"The target database already has data in {t.name}; nothing was copied")
        for t in Base.metadata.sorted_tables:
            n = 0
            for rows in src.execution_options(yield_per=1000).execute(select(t)).mappings().partitions():
                dst.execute(insert(t), [dict(r) for r in rows])
                n += len(rows)
            if dst.scalar(select(func.count()).select_from(t)) != n:
                raise SystemExit(f"Row count mismatch in {t.name}; nothing was copied")
            counts[t.name] = n
        if target.dialect.name == "postgresql":
            # Rows came with their ids, so the counters must continue after the highest one.
            for t in Base.metadata.sorted_tables:
                if "id" in t.c and t.c.id.type.python_type is int:
                    dst.execute(text(f"SELECT setval(pg_get_serial_sequence('{t.name}', 'id'), COALESCE((SELECT MAX(id) FROM {t.name}), 0) + 1, false)"))
    return counts
