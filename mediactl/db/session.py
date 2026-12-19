"""
    Local-first media indexing and deduplication CLI.
    Copyright (C) 2026  Dario Palladino

    This program is free software: you can redistribute it and/or modify
    it under the terms of the GNU General Public License as published by
    the Free Software Foundation, either version 3 of the License, or
    (at your option) any later version.

    This program is distributed in the hope that it will be useful,
    but WITHOUT ANY WARRANTY; without even the implied warranty of
    MERCHANTABILITY or FITNESS FOR A PARTICULAR PURPOSE.  See the
    GNU General Public License for more details.

    You should have received a copy of the GNU General Public License
    along with this program.  If not, see <http://www.gnu.org/licenses/>.

Database engine, session factory, and schema initialisation.

Usage:
    from mediactl.db.session import get_session, init_db

    init_db(db_path)  # call once at startup
    with get_session() as session:
        session.add(...)
        session.commit()
"""
from __future__ import annotations

from collections.abc import Generator
from contextlib import contextmanager
from pathlib import Path

import structlog
from sqlalchemy import event, inspect, text
from sqlmodel import Session, SQLModel, create_engine

log = structlog.get_logger()

_engine = None


def get_engine():
    """Return current engine (must call init_db first)."""
    if _engine is None:
        raise RuntimeError("Database not initialised. Call init_db() first.")
    return _engine


def _migrate_missing_columns(engine) -> None:
    """Add columns declared on SQLModel tables but missing from an existing
    on-disk schema. create_all() only creates missing tables — it never alters
    an existing table — so a column added to a model after the DB file already
    exists needs this to reach it.
    """
    inspector = inspect(engine)
    existing_tables = set(inspector.get_table_names())

    with engine.begin() as conn:
        for table in SQLModel.metadata.sorted_tables:
            if table.name not in existing_tables:
                continue
            existing_columns = {col["name"] for col in inspector.get_columns(table.name)}
            for column in table.columns:
                if column.name in existing_columns:
                    continue
                col_type = column.type.compile(dialect=engine.dialect)
                conn.execute(text(f'ALTER TABLE "{table.name}" ADD COLUMN "{column.name}" {col_type}'))
                log.info("database.migrated_column", table=table.name, column=column.name)

                if table.name == "files" and column.name == "path_type":
                    # Backfill from smb_uri instead of leaving the new column
                    # NULL, so rows indexed before this column existed are
                    # immediately usable by readers that branch on path_type.
                    conn.execute(
                        text(
                            "UPDATE files SET path_type = "
                            "CASE WHEN smb_uri IS NOT NULL THEN 'remote' ELSE 'local' END "
                            "WHERE path_type IS NULL"
                        )
                    )
                    log.info("database.backfilled_column", table=table.name, column=column.name)


def init_db(db_path: Path, embedding_dimension: int | None = None) -> None:
    """Initialise SQLite engine, create missing tables, and add missing columns
    to existing tables.

    Safe to call multiple times; schema created/migrated only if absent.

    If ``embedding_dimension`` is provided, the sqlite-vec virtual table
    (``vec_knowledge``) for knowledge embeddings is also created/verified. It is
    optional because the dimension depends on the configured embedding model,
    which is not always known at DB-init time; callers that know it (e.g. the
    CLI/webapp startup) pass it so the vec table is ready before first use.
    """
    global _engine  # noqa: PLW0603

    db_path.parent.mkdir(parents=True, exist_ok=True)
    url = f"sqlite:///{db_path}"
    _engine = create_engine(url, echo=False, connect_args={"check_same_thread": False})

    # Enable WAL mode for concurrent read performance
    @event.listens_for(_engine, "connect")
    def _set_wal(dbapi_conn, _):
        dbapi_conn.execute("PRAGMA journal_mode=WAL")
        dbapi_conn.execute("PRAGMA foreign_keys=ON")

    # Import models before create_all so SQLModel metadata is fully populated.
    # Without this, table creation can miss models that have not been imported yet.
    from mediactl.db import models  # noqa: F401
    from mediactl.semantic import models as _semantic_models  # noqa: F401

    SQLModel.metadata.create_all(_engine)
    _migrate_missing_columns(_engine)

    if embedding_dimension is not None:
        from mediactl.semantic.models import ensure_vec_table

        ensure_vec_table(_engine, embedding_dimension)

    log.info("database.initialised", path=str(db_path))


@contextmanager
def get_session() -> Generator[Session, None, None]:
    """Context manager yielding a SQLModel Session."""
    # autoflush=False: the scan loop issues a SELECT per file while a row from
    # the previous iteration is still pending, and autoflush would turn each of
    # those lookups into a write round trip — defeating the commit batching.
    # Every query in this codebase reads rows it did not itself just add, so
    # nothing depends on pending state being visible.
    with Session(get_engine(), autoflush=False) as session:
        yield session


def readonly_engine(db_path: Path):
    """Create a dedicated read-only engine for db_path, independent of the
    module-global read-write engine used by init_db()/get_session().

    For tools (e.g. the MCP server) that must never risk mutating the index —
    SQLite enforces the read-only constraint itself, not just this wrapper.
    Safe to use concurrently with a live WAL-mode writer (e.g. an in-progress
    `scan`): readers see committed writes without blocking or being blocked.
    """
    if not db_path.exists():
        raise FileNotFoundError(f"Database not found: {db_path}")
    url = f"sqlite:///file:{db_path}?mode=ro&uri=true"
    return create_engine(url, echo=False, connect_args={"check_same_thread": False})


@contextmanager
def get_readonly_session(db_path: Path) -> Generator[Session, None, None]:
    """Context manager yielding a read-only SQLModel Session for db_path."""
    engine = readonly_engine(db_path)
    try:
        with Session(engine) as session:
            yield session
    finally:
        engine.dispose()
