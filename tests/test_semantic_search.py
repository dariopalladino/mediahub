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

Tests for mediactl.semantic.search (phase 03, task 2): bounded KNN retrieval
with self/stale exclusion, Python-side cosine scoring, threshold filtering,
and entity/topic overlap. No real AI — fixed 4-dim vectors."""
from __future__ import annotations

import json
import struct
from pathlib import Path

import pytest
from sqlalchemy import text

from mediactl.db.session import get_session, init_db
from mediactl.semantic.models import (
    KnowledgeRecord,
    VecDimensionMismatch,
    load_vec_extension,
)
from mediactl.semantic.search import retrieve_candidates

DIM = 4


@pytest.fixture
def db(tmp_path: Path):
    """Fresh temp DB per test, with the vec table at DIM dimensions."""
    init_db(tmp_path / "test.db", embedding_dimension=DIM)


def _insert_record(session, sha256, vector, topics=None, entities=None, status="done"):
    rec = KnowledgeRecord(
        knowledge_id="kn_" + sha256[:16], sha256=sha256, title="t",
        topics=json.dumps(topics) if topics else None,
        entities_json=json.dumps(entities) if entities else None,
        status=status, processed_at="2026-01-01T00:00:00+00:00",
    )
    session.add(rec)
    session.flush()
    load_vec_extension(session.connection().connection.dbapi_connection)
    blob = struct.pack(f"<{DIM}f", *vector)
    session.execute(
        text("INSERT INTO vec_knowledge (rowid, embedding) VALUES (:r,:e)"),
        {"r": rec.id, "e": blob},
    )
    session.commit()
    return rec.id


def test_retrieve_orders_by_similarity(db: None) -> None:
    """A near neighbour ranks first with a higher cosine than an orthogonal one."""
    src_vec = [1.0, 0.0, 0.0, 0.0]
    with get_session() as session:
        src = _insert_record(session, "a" * 64, src_vec)
        near = _insert_record(session, "b" * 64, [0.9, 0.1, 0.0, 0.0])
        ortho = _insert_record(session, "c" * 64, [0.0, 1.0, 0.0, 0.0])
        results = retrieve_candidates(
            session, src, src_vec, top_k=10, similarity_threshold=0.0
        )

    assert [c.record_id for c in results] == [near, ortho]
    assert results[0].similarity > results[1].similarity


def test_retrieve_excludes_self(db: None) -> None:
    """The source record's own rowid never appears among its candidates."""
    src_vec = [1.0, 0.0, 0.0, 0.0]
    with get_session() as session:
        src = _insert_record(session, "a" * 64, src_vec)
        other = _insert_record(session, "b" * 64, [1.0, 0.0, 0.0, 0.0])
        results = retrieve_candidates(
            session, src, src_vec, top_k=10, similarity_threshold=0.0
        )

    ids = [c.record_id for c in results]
    assert src not in ids
    assert other in ids


def test_retrieve_bounded_to_top_k(db: None) -> None:
    """With 5 eligible neighbours and top_k=2, exactly 2 candidates come back."""
    src_vec = [1.0, 0.0, 0.0, 0.0]
    with get_session() as session:
        src = _insert_record(session, "a" * 64, src_vec)
        for i in range(5):
            _insert_record(session, f"e{i}" * 20, [1.0, i * 0.01, 0.0, 0.0])
        results = retrieve_candidates(
            session, src, src_vec, top_k=2, similarity_threshold=0.0
        )

    assert len(results) == 2


def test_retrieve_computes_overlap(db: None) -> None:
    """Shared entity names (case-insensitive) and topics are reported per candidate."""
    src_vec = [1.0, 0.0, 0.0, 0.0]
    with get_session() as session:
        src = _insert_record(
            session,
            "a" * 64,
            src_vec,
            topics=["machine-learning"],
            entities=[{"name": "Alice", "type": "person"}, {"name": "Bob", "type": "person"}],
        )
        cand = _insert_record(
            session,
            "b" * 64,
            [0.9, 0.1, 0.0, 0.0],
            topics=["machine-learning", "databases"],
            entities=[{"name": "alice", "type": "person"}, {"name": "Carol", "type": "org"}],
        )
        results = retrieve_candidates(
            session, src, src_vec, top_k=10, similarity_threshold=0.0
        )

    c = next(x for x in results if x.record_id == cand)
    assert "Alice" in c.shared_entities  # matched case-insensitively, source casing
    assert "Bob" not in c.shared_entities
    assert c.shared_topics == ["machine-learning"]


def test_retrieve_dimension_mismatch_raises(db: None) -> None:
    """A query vector whose length differs from the stored dimension raises cleanly."""
    with get_session() as session:
        _insert_record(session, "a" * 64, [1.0, 0.0, 0.0, 0.0])
        with pytest.raises((VecDimensionMismatch, ValueError)):
            retrieve_candidates(session, 1, [1.0, 0.0, 0.0])


def test_retrieve_skips_stale(db: None) -> None:
    """A stale record that is the nearest neighbour is excluded from results."""
    src_vec = [1.0, 0.0, 0.0, 0.0]
    with get_session() as session:
        src = _insert_record(session, "a" * 64, src_vec)
        stale = _insert_record(
            session, "b" * 64, [1.0, 0.0, 0.0, 0.0], status="stale"
        )
        far = _insert_record(session, "c" * 64, [0.5, 0.5, 0.0, 0.0])
        results = retrieve_candidates(
            session, src, src_vec, top_k=10, similarity_threshold=0.0
        )

    ids = [c.record_id for c in results]
    assert stale not in ids
    assert far in ids
