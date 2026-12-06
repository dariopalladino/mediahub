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

Tests for the semantic knowledge-base schema (SQLModel tables + sqlite-vec)."""
from __future__ import annotations

import sqlite3
from pathlib import Path

import pytest
from sqlalchemy import inspect

from mediactl.db.session import get_engine, init_db

# The 8 semantic tables created by the SQLModel models in
# mediactl/semantic/models.py. (The sqlite-vec virtual table vec_knowledge is
# created separately by ensure_vec_table, not by create_all.)
SEMANTIC_TABLES = {
    "knowledge_records",
    "knowledge_files",
    "entities",
    "knowledge_entities",
    "relationships",
    "semantic_jobs",
    "semantic_job_runs",
    "semantic_asset_state",
}

# The 8 relationship types from the spec, in order.
EXPECTED_RELATIONSHIP_TYPES = (
    "related_to",
    "same_topic",
    "same_event",
    "same_entity",
    "references",
    "derived_from",
    "semantic_similarity",
    "part_of",
)


def test_knowledge_tables_created(tmp_path: Path) -> None:
    """init_db on a fresh DB creates all 8 semantic tables."""
    db_path = tmp_path / "fresh.db"
    init_db(db_path)

    names = set(inspect(get_engine()).get_table_names())
    assert names >= SEMANTIC_TABLES


def test_vec_table_created_with_dimension(tmp_path: Path) -> None:
    """ensure_vec_table creates the vec_knowledge virtual table."""
    from mediactl.semantic.models import ensure_vec_table

    db_path = tmp_path / "vec.db"
    init_db(db_path)
    ensure_vec_table(get_engine(), 8)

    names = set(inspect(get_engine()).get_table_names())
    assert "vec_knowledge" in names


def test_vec_dimension_mismatch_raises(tmp_path: Path) -> None:
    """ensure_vec_table with a different dimension than the existing table raises."""
    from mediactl.semantic.models import VecDimensionMismatch, ensure_vec_table

    db_path = tmp_path / "mismatch.db"
    init_db(db_path)
    ensure_vec_table(get_engine(), 8)

    with pytest.raises(VecDimensionMismatch):
        ensure_vec_table(get_engine(), 16)


def test_relationship_type_values() -> None:
    """RELATIONSHIP_TYPE_VALUES is exactly the 8 spec types, in order."""
    from mediactl.semantic.models import RELATIONSHIP_TYPE_VALUES

    assert RELATIONSHIP_TYPE_VALUES == EXPECTED_RELATIONSHIP_TYPES


def test_existing_db_gains_semantic_tables(tmp_path: Path) -> None:
    """A DB created with only the old schema gains the semantic tables on re-init."""
    db_path = tmp_path / "legacy.db"

    # Build a pre-semantic DB by hand: only the files table, mirroring what an
    # old mediactl install would have on disk. Raw SQL is used so the semantic
    # models are not imported (and thus not registered in SQLModel.metadata)
    # before init_db runs.
    conn = sqlite3.connect(db_path)
    try:
        conn.execute(
            """
            CREATE TABLE files (
                id INTEGER PRIMARY KEY,
                path TEXT UNIQUE NOT NULL,
                smb_uri TEXT,
                filename TEXT NOT NULL,
                first_seen_at TEXT NOT NULL,
                last_seen_at TEXT NOT NULL,
                indexed_at TEXT NOT NULL,
                scan_status TEXT
            )
            """
        )
        conn.commit()
    finally:
        conn.close()

    init_db(db_path)

    names = set(inspect(get_engine()).get_table_names())
    assert names >= SEMANTIC_TABLES
