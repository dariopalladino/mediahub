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

SQLModel table definitions for the Semantic Knowledge Engine.

Knowledge records are content-level (one per unique sha256) with a file->record
link table; embeddings live in a sqlite-vec virtual table (vec_knowledge) in the
same database file; relationships are relational node/edge tables. Jobs persist
in SQLite so they survive restarts and coordinate per-asset locks.

Schema per docs/superpowers/specs/2026-12-06-semantic-knowledge-engine-design.md
"""
from __future__ import annotations

import re

from sqlalchemy import text
from sqlmodel import Field, SQLModel

# The 8 relationship types from the spec. Single source of truth: Task 2 derives
# its Literal type from this tuple, and Relationship.type is validated against it.
RELATIONSHIP_TYPE_VALUES: tuple[str, ...] = (
    "related_to",
    "same_topic",
    "same_event",
    "same_entity",
    "references",
    "derived_from",
    "semantic_similarity",
    "part_of",
)


class VecDimensionMismatch(Exception):
    """Raised when the existing vec_knowledge table was created with a different
    embedding dimension than requested. The table is left untouched — the caller
    must decide how to reconcile (e.g. re-embed, or drop and recreate)."""


class KnowledgeRecord(SQLModel, table=True):
    """Content-level knowledge record: one per unique file sha256."""

    __tablename__ = "knowledge_records"

    id: int | None = Field(default=None, primary_key=True)
    # Stable human-facing identifier: "kn_" + sha256[:16].
    knowledge_id: str = Field(unique=True, index=True, nullable=False)
    sha256: str = Field(unique=True, index=True, nullable=False)
    title: str | None = Field(default=None)
    description: str | None = Field(default=None)
    summary: str | None = Field(default=None)
    # JSON-encoded list of topic strings.
    topics: str | None = Field(default=None)
    # JSON-encoded list of {name, type} — a denormalised snapshot for display;
    # the canonical entities live in Entity, linked via KnowledgeEntity.
    entities_json: str | None = Field(default=None)
    # JSON-encoded list of ISO date strings.
    dates_json: str | None = Field(default=None)
    # JSON-encoded list of location strings.
    locations_json: str | None = Field(default=None)
    model_name: str | None = Field(default=None)
    processor_version: str | None = Field(default=None)
    # 'active' or 'stale'. A record goes stale when its file's hash changes.
    status: str = Field(nullable=False)
    processed_at: str = Field(nullable=False)


class KnowledgeFile(SQLModel, table=True):
    """Link between a file and the knowledge record for its content."""

    __tablename__ = "knowledge_files"

    file_id: int = Field(foreign_key="files.id", primary_key=True)
    record_id: int = Field(foreign_key="knowledge_records.id", primary_key=True)


class Entity(SQLModel, table=True):
    """Canonical entity (person/place/org/event/...)."""

    __tablename__ = "entities"

    id: int | None = Field(default=None, primary_key=True)
    name: str = Field(index=True, nullable=False)
    # e.g. person / place / org / event; free-form, may be absent.
    type: str | None = Field(default=None)
    normalized_name: str = Field(index=True, nullable=False)


class KnowledgeEntity(SQLModel, table=True):
    """Link between a knowledge record and an entity, with evidence."""

    __tablename__ = "knowledge_entities"

    record_id: int = Field(foreign_key="knowledge_records.id", primary_key=True)
    entity_id: int = Field(foreign_key="entities.id", primary_key=True)
    evidence: str | None = Field(default=None)
    confidence: float | None = Field(default=None)


class Relationship(SQLModel, table=True):
    """Directed edge between two knowledge records."""

    __tablename__ = "relationships"

    id: int | None = Field(default=None, primary_key=True)
    source_record_id: int = Field(foreign_key="knowledge_records.id", index=True, nullable=False)
    target_record_id: int = Field(foreign_key="knowledge_records.id", index=True, nullable=False)
    # One of RELATIONSHIP_TYPE_VALUES.
    type: str = Field(index=True, nullable=False)
    justification: str = Field(nullable=False)
    # JSON-encoded supporting evidence.
    evidence_json: str | None = Field(default=None)
    confidence: float = Field(nullable=False)
    # 'proposed' | 'confirmed' | 'rejected'.
    status: str = Field(nullable=False)
    created_at: str = Field(nullable=False)


class KnowledgeCluster(SQLModel, table=True):
    """A group of semantically similar knowledge records (phase 05 clustering).

    Auto-created by init_db via create_all. ``fingerprint`` is the sha256 hex
    of the sorted member record ids joined by "," — it makes the clustering
    sweep idempotent: a second sweep over unchanged records finds an existing
    cluster with the same fingerprint and makes no new LLM calls. ``insight`` /
    ``insight_confidence`` are written later by the consolidation sweep.
    """

    __tablename__ = "knowledge_clusters"

    id: int | None = Field(default=None, primary_key=True)
    # sha256 hex of the sorted member record ids joined by ",".
    fingerprint: str = Field(unique=True, index=True, nullable=False)
    name: str | None = Field(default=None)
    summary: str | None = Field(default=None)
    # Written by the consolidation sweep (phase 05, task 4).
    insight: str | None = Field(default=None)
    insight_confidence: float | None = Field(default=None)
    created_at: str = Field(nullable=False)


class KnowledgeClusterMember(SQLModel, table=True):
    """Link between a knowledge cluster and one of its member records."""

    __tablename__ = "knowledge_cluster_members"

    cluster_id: int = Field(foreign_key="knowledge_clusters.id", primary_key=True)
    record_id: int = Field(foreign_key="knowledge_records.id", primary_key=True)


class SemanticJob(SQLModel, table=True):
    """A named, repeatable semantic processing job."""

    __tablename__ = "semantic_jobs"

    id: int | None = Field(default=None, primary_key=True)
    name: str = Field(unique=True, nullable=False)
    # JSON-encoded {categories, extensions, directories} filter.
    filters_json: str | None = Field(default=None)
    # 'manual' or 'cron'.
    trigger: str = Field(nullable=False)
    cron_expr: str | None = Field(default=None)
    provider: str = Field(nullable=False)
    model_name: str = Field(nullable=False)
    batch_size: int = Field(default=10, nullable=False)
    concurrency: int = Field(default=1, nullable=False)
    cost_limit_tokens: int | None = Field(default=None)
    # 'active' or 'paused'.
    status: str = Field(nullable=False)
    created_at: str = Field(nullable=False)


class SemanticJobRun(SQLModel, table=True):
    """A single execution of a semantic job."""

    __tablename__ = "semantic_job_runs"

    id: int | None = Field(default=None, primary_key=True)
    job_id: int = Field(foreign_key="semantic_jobs.id", index=True, nullable=False)
    # 'pending' | 'running' | 'completed' | 'failed' | 'cancelled' | 'interrupted'.
    status: str = Field(nullable=False)
    started_at: str | None = Field(default=None)
    completed_at: str | None = Field(default=None)
    files_total: int = Field(default=0, nullable=False)
    files_done: int = Field(default=0, nullable=False)
    error: str | None = Field(default=None)


class SemanticAssetState(SQLModel, table=True):
    """Per-file processing state for the semantic pipeline (per-asset lock)."""

    __tablename__ = "semantic_asset_state"

    file_id: int = Field(foreign_key="files.id", primary_key=True)
    record_id: int | None = Field(default=None, foreign_key="knowledge_records.id")
    # 'pending' | 'processing' | 'done' | 'failed' | 'skipped'.
    status: str = Field(index=True, nullable=False)
    last_hash: str | None = Field(default=None)
    error: str | None = Field(default=None)
    updated_at: str = Field(nullable=False)


def load_vec_extension(dbapi_conn) -> None:
    """Load the sqlite-vec extension on a single DBAPI connection.

    The extension is per-connection: a virtual table created on one connection
    is unusable from any other (``no such module: vec0``) unless the extension
    is loaded there too. Call this on every connection that will read or write
    ``vec_knowledge`` — the pipeline loads it on its per-asset session's
    connection before persisting, and tests load it on raw ``sqlite3``
    connections before querying. Loading an already-loaded extension is a no-op
    in SQLite, so this is safe to call repeatedly.

    The import is lazy so that importing this module — and therefore
    ``init_db`` — does not require sqlite-vec to be installed; only the callers
    of this function need it.
    """
    import sqlite_vec  # lazy: keep module import independent of the extension

    dbapi_conn.enable_load_extension(True)
    sqlite_vec.load(dbapi_conn)
    dbapi_conn.enable_load_extension(False)


def ensure_vec_table(engine, dimension: int) -> None:
    """Create the sqlite-vec virtual table for knowledge embeddings if absent.

    Creates ``vec_knowledge`` with a single ``embedding float[<dimension>]``
    column whose rowid maps to ``knowledge_records.id``. Idempotent: calling it
    again with the same dimension is a no-op. If the table already exists with a
    *different* dimension, raises :class:`VecDimensionMismatch` and leaves the
    table untouched.

    The sqlite-vec extension is loaded on demand (lazy import) so that importing
    this module — and therefore ``init_db`` — does not require sqlite-vec to be
    installed; only this function needs it.
    """
    with engine.begin() as conn:
        dbapi = conn.connection.dbapi_connection
        load_vec_extension(dbapi)

        row = conn.execute(
            text("SELECT sql FROM sqlite_master WHERE name='vec_knowledge'")
        ).fetchone()

        if row is None:
            conn.execute(
                text(
                    "CREATE VIRTUAL TABLE IF NOT EXISTS vec_knowledge "
                    f"USING vec0(embedding float[{dimension}])"
                )
            )
        else:
            match = re.search(r"float\[(\d+)\]", row[0] or "")
            existing = int(match.group(1)) if match else None
            if existing != dimension:
                raise VecDimensionMismatch(
                    f"vec_knowledge exists with dimension {existing}, "
                    f"but {dimension} was requested. Drop the table or re-embed."
                )
