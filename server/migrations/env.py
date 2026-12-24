from alembic import context

from app import models  # noqa: F401  (registers the tables)
from app.db import Base
from app.db import engine as default_engine

engine = context.config.attributes.get("engine") or default_engine

with engine.connect() as conn:
    if conn.dialect.name == "sqlite":
        # A rebuild drops the old table; with foreign keys on, that would cascade and delete every child row.
        conn.exec_driver_sql("PRAGMA foreign_keys=OFF")
        conn.commit()
    # Batch mode rebuilds tables on SQLite, which cannot ALTER most things in place.
    context.configure(connection=conn, target_metadata=Base.metadata, render_as_batch=conn.dialect.name == "sqlite", compare_type=True)
    with context.begin_transaction():
        context.run_migrations()
    if conn.dialect.name == "sqlite":
        conn.exec_driver_sql("PRAGMA foreign_keys=ON")
