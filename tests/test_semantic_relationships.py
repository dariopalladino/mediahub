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

Tests for mediactl.semantic.relationships (phase 03, task 4): the
relationship-reasoning stage. It wraps bounded retrieval and asks an LLM to
propose relationships between a source record and its retrieved candidates,
persisting only proposals that are (a) supported by an actually-retrieved
candidate and (b) carry a non-empty justification. No real AI — a FakeLLM
returns fixed JSON and records the prompts it was given."""
from __future__ import annotations

import json
import struct
from pathlib import Path

import pytest
from sqlalchemy import text
from sqlmodel import select

from mediactl.db.session import get_session, init_db
from mediactl.semantic.models import (
    KnowledgeRecord,
    Relationship,
    load_vec_extension,
)
from mediactl.semantic.providers.base import LanguageModel
from mediactl.semantic.relationships import (
    generate_candidates,
    validate_relationships,
)

DIM = 4


class FakeLLM(LanguageModel):
    """LanguageModel fake returning a fixed response; records the prompts."""

    name = "fake-llm"

    def __init__(self, response: str) -> None:
        self.response = response
        self.calls: list[tuple[str, str]] = []

    def complete(self, system: str, user: str) -> str:
        self.calls.append((system, user))
        return self.response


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


def _count_relationships(session) -> int:
    return len(session.exec(select(Relationship)).all())


def test_generate_candidates_bounded(db: None) -> None:
    """generate_candidates is a thin wrapper over retrieve_candidates (top_k honoured)."""
    src_vec = [1.0, 0.0, 0.0, 0.0]
    with get_session() as session:
        src = _insert_record(session, "a" * 64, src_vec)
        for i in range(5):
            _insert_record(session, f"e{i}" * 20, [1.0, i * 0.01, 0.0, 0.0])
        results = generate_candidates(session, src, src_vec, top_k=2)

    assert len(results) <= 2


def test_validate_persists_supported(db: None) -> None:
    """A proposal for a real retrieved candidate with a justification is persisted."""
    src_vec = [1.0, 0.0, 0.0, 0.0]
    with get_session() as session:
        src = _insert_record(session, "a" * 64, src_vec)
        cand = _insert_record(
            session, "b" * 64, [1.0, 0.0, 0.0, 0.0],
            topics=["ml"], entities=[{"name": "Alice", "type": "person"}],
        )
        candidates = generate_candidates(session, src, src_vec)
        cand_kid = "kn_" + ("b" * 64)[:16]
        llm = FakeLLM(json.dumps([
            {"target_knowledge_id": cand_kid, "type": "same_entity",
             "justification": "Both mention Alice.", "confidence": 0.9},
        ]))
        validate_relationships(session, src, candidates, llm)

    with get_session() as session:
        rows = session.exec(select(Relationship)).all()

    assert len(rows) == 1
    row = rows[0]
    # source is the record we validated from; target is the candidate's record id.
    assert row.source_record_id == src
    assert row.target_record_id == cand
    assert row.type == "same_entity"
    assert row.status == "proposed"
    assert row.justification and row.justification.strip() != ""
    assert 0.0 <= row.confidence <= 1.0


def test_validate_drops_unretrieved_and_empty(db: None) -> None:
    """Proposals for a non-retrieved id, or with an empty justification, persist nothing."""
    src_vec = [1.0, 0.0, 0.0, 0.0]
    with get_session() as session:
        src = _insert_record(session, "a" * 64, src_vec)
        _insert_record(session, "b" * 64, [1.0, 0.0, 0.0, 0.0])
        candidates = generate_candidates(session, src, src_vec)
        cand_kid = "kn_" + ("b" * 64)[:16]
        llm = FakeLLM(json.dumps([
            # (a) target not among the retrieved candidates -> fabrication guard.
            {"target_knowledge_id": "kn_" + ("z" * 16), "type": "related_to",
             "justification": "Fabricated target.", "confidence": 0.8},
            # (b) real candidate but empty justification -> rejected by schema.
            {"target_knowledge_id": cand_kid, "type": "related_to",
             "justification": "", "confidence": 0.8},
        ]))
        validate_relationships(session, src, candidates, llm)

    with get_session() as session:
        assert _count_relationships(session) == 0


def test_validate_dedupes_existing(db: None) -> None:
    """Running validation twice with the same proposal does not insert a duplicate."""
    src_vec = [1.0, 0.0, 0.0, 0.0]
    with get_session() as session:
        src = _insert_record(session, "a" * 64, src_vec)
        _insert_record(session, "b" * 64, [1.0, 0.0, 0.0, 0.0])
        candidates = generate_candidates(session, src, src_vec)
        cand_kid = "kn_" + ("b" * 64)[:16]
        payload = json.dumps([
            {"target_knowledge_id": cand_kid, "type": "same_topic",
             "justification": "Same topic.", "confidence": 0.7},
        ])
        validate_relationships(session, src, candidates, FakeLLM(payload))
        # Second run: same proposal again.
        validate_relationships(session, src, candidates, FakeLLM(payload))

    with get_session() as session:
        assert _count_relationships(session) == 1


def test_validate_prompt_wraps_data(db: None) -> None:
    """The user prompt wraps all record-derived content in <data>...</data>."""
    src_vec = [1.0, 0.0, 0.0, 0.0]
    with get_session() as session:
        src = _insert_record(session, "a" * 64, src_vec)
        _insert_record(
            session, "b" * 64, [1.0, 0.0, 0.0, 0.0],
            topics=["ml"], entities=[{"name": "Alice", "type": "person"}],
        )
        candidates = generate_candidates(session, src, src_vec)
        llm = FakeLLM(json.dumps([]))
        validate_relationships(session, src, candidates, llm)

    assert len(llm.calls) == 1
    _system, user = llm.calls[0]
    assert "<data>" in user
    assert "</data>" in user
