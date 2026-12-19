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

Tests for mediactl.semantic.refinement (phase 05, task 3): the bounded
collection-level sweep that takes proposed relationship edges and has an LLM
confirm or reject each one, storing the decision in the edge's evidence. No
real AI — a FakeLLM branches on the "relationship refinement assistant"
system-prompt marker and returns fixed JSON.

Seeding mirrors tests/test_semantic_export.py (init_db with DIM=8,
_add_record-style helpers); Relationship rows are seeded directly with
status="proposed".
"""
from __future__ import annotations

import json
import sqlite3
from pathlib import Path

import pytest
from sqlmodel import Session

from mediactl.db.session import get_session, init_db
from mediactl.semantic.models import (
    RELATIONSHIP_TYPE_VALUES,
    KnowledgeRecord,
    Relationship,
)
from mediactl.semantic.providers import Providers
from mediactl.semantic.providers.base import EmbeddingModel, LanguageModel, ProviderError
from mediactl.semantic.refinement import MAX_REFINE_PER_SWEEP, refine_relationships

DIM = 8


class FakeLLM(LanguageModel):
    """LanguageModel fake branching on the refinement marker; records prompts."""

    name = "fake-llm"

    def __init__(self, response: str) -> None:
        self.response = response
        self.calls: list[tuple[str, str]] = []

    def complete(self, system: str, user: str) -> str:
        self.calls.append((system, user))
        if "relationship refinement assistant" in system:
            return self.response
        return "{}"


class FlakyLLM(LanguageModel):
    """LanguageModel fake that raises ProviderError on its FIRST refinement call.

    Mirrors FakeLLM's branching but fails once (simulating a transient backend
    error mid-sweep) and returns valid confirm JSON on every later refinement
    call. Used to prove a per-item LLM failure does not abort the sweep.
    """

    name = "flaky-llm"

    def __init__(self, response: str) -> None:
        self.response = response
        self.calls: list[tuple[str, str]] = []

    def complete(self, system: str, user: str) -> str:
        self.calls.append((system, user))
        if "relationship refinement assistant" in system:
            if len(self.calls) == 1:
                raise ProviderError("simulated backend failure")
            return self.response
        return "{}"


class FakeEmbedding(EmbeddingModel):
    """Minimal EmbeddingModel stub — refinement never calls it."""

    name = "fake-embed"

    def embed(self, texts: list[str]) -> list[list[float]]:
        return [[0.1] * DIM for _ in texts]


def _make_providers(llm_response: str) -> Providers:
    return Providers(
        llm=FakeLLM(llm_response), vision=None, embedding=FakeEmbedding(), transcription=None
    )


@pytest.fixture
def db(tmp_path: Path):
    """Fresh temp DB per test (DIM=8 vec table, mirroring the export tests)."""
    init_db(tmp_path / "test.db", embedding_dimension=DIM)


def _add_record(session: Session, n: int, *, status: str = "done") -> KnowledgeRecord:
    """Insert a knowledge record and return it (id captured after commit)."""
    rec = KnowledgeRecord(
        knowledge_id=f"kn_{n:016x}",
        sha256=f"{n:064x}",
        title=f"Record {n}",
        summary=f"Summary of record {n}.",
        topics=json.dumps([f"topic{n}"]),
        entities_json=json.dumps([{"name": f"Entity{n}", "type": "person"}]),
        status=status,
        processed_at="2026-01-01T00:00:00+00:00",
    )
    session.add(rec)
    session.commit()
    session.refresh(rec)
    return rec


def _add_edge(
    session: Session,
    source_id: int,
    target_id: int,
    *,
    type_: str = "same_topic",
    evidence: dict | None = None,
) -> int:
    """Insert a proposed Relationship edge and return its id."""
    rel = Relationship(
        source_record_id=source_id,
        target_record_id=target_id,
        type=type_,
        justification="Proposed by discovery.",
        evidence_json=json.dumps(evidence) if evidence is not None else None,
        confidence=0.7,
        status="proposed",
        created_at="2026-01-02T00:00:00+00:00",
    )
    session.add(rel)
    session.commit()
    session.refresh(rel)
    return rel.id


def _get_edge(session: Session, edge_id: int) -> Relationship:
    edge = session.get(Relationship, edge_id)
    assert edge is not None
    return edge


def test_refine_confirms_supported_edge(db: None) -> None:
    """A confirm decision sets status and merges the refinement into evidence."""
    providers = _make_providers(
        json.dumps({"decision": "confirm", "reason": "Both records cover the launch."})
    )

    with get_session() as session:
        a = _add_record(session, 1)
        b = _add_record(session, 2)
        edge_id = _add_edge(
            session, a.id, b.id, evidence={"similarity": 0.9, "shared_entities": ["Alice"]}
        )

    with get_session() as session:
        result = refine_relationships(session, providers)

    assert result == {"confirmed": 1, "rejected": 0}
    with get_session() as session:
        edge = _get_edge(session, edge_id)
        assert edge.status == "confirmed"
        evidence = json.loads(edge.evidence_json or "{}")
    # Original evidence preserved, refinement merged in.
    assert evidence["similarity"] == 0.9
    assert evidence["shared_entities"] == ["Alice"]
    assert evidence["refinement"] == {
        "decision": "confirm",
        "reason": "Both records cover the launch.",
    }


def test_refine_rejects_unsupported_edge(db: None) -> None:
    """A reject decision sets status to rejected and records the reason."""
    providers = _make_providers(
        json.dumps({"decision": "reject", "reason": "No shared subject matter."})
    )

    with get_session() as session:
        a = _add_record(session, 1)
        b = _add_record(session, 2)
        edge_id = _add_edge(session, a.id, b.id)

    with get_session() as session:
        result = refine_relationships(session, providers)

    assert result == {"confirmed": 0, "rejected": 1}
    with get_session() as session:
        edge = _get_edge(session, edge_id)
        assert edge.status == "rejected"
        evidence = json.loads(edge.evidence_json or "{}")
    assert evidence["refinement"] == {
        "decision": "reject",
        "reason": "No shared subject matter.",
    }


def test_refine_invalid_json_leaves_proposed(db: None) -> None:
    """Schema-invalid LLM output leaves the edge proposed; sweep continues (Review Focus #3)."""
    providers = _make_providers("not json at all")

    with get_session() as session:
        a = _add_record(session, 1)
        b = _add_record(session, 2)
        edge_id = _add_edge(session, a.id, b.id)

    with get_session() as session:
        result = refine_relationships(session, providers)

    assert result == {"confirmed": 0, "rejected": 0}
    with get_session() as session:
        edge = _get_edge(session, edge_id)
        assert edge.status == "proposed"
        assert edge.evidence_json is None  # untouched


def test_refine_bounded_to_max_per_sweep(db: None) -> None:
    """Only MAX_REFINE_PER_SWEEP edges are refined per sweep, lowest ids first."""
    providers = _make_providers(json.dumps({"decision": "confirm", "reason": "ok"}))

    with get_session() as session:
        records = [_add_record(session, n) for n in range(12)]
        pairs = [(i, j) for i in range(12) for j in range(i + 1, 12)]
        edge_ids = [
            _add_edge(
                session, records[a].id, records[b].id, type_=RELATIONSHIP_TYPE_VALUES[k % 8]
            )
            for k, (a, b) in enumerate(pairs[: MAX_REFINE_PER_SWEEP + 5])
        ]

    with get_session() as session:
        result = refine_relationships(session, providers)

    assert result == {"confirmed": MAX_REFINE_PER_SWEEP, "rejected": 0}
    with get_session() as session:
        statuses = [_get_edge(session, eid).status for eid in edge_ids]
    # Deterministic by Relationship.id order: the lowest ids are refined first.
    assert statuses[:MAX_REFINE_PER_SWEEP] == ["confirmed"] * MAX_REFINE_PER_SWEEP
    assert statuses[MAX_REFINE_PER_SWEEP:] == ["proposed"] * 5


def test_refine_idempotent(db: None) -> None:
    """A second sweep over already-decided edges refines nothing (only 'proposed' is touched)."""
    llm_response = json.dumps({"decision": "confirm", "reason": "ok"})

    with get_session() as session:
        a = _add_record(session, 1)
        b = _add_record(session, 2)
        _add_edge(session, a.id, b.id)

    with get_session() as session:
        first = refine_relationships(session, _make_providers(llm_response))

    providers = _make_providers(llm_response)
    with get_session() as session:
        second = refine_relationships(session, providers)

    assert first == {"confirmed": 1, "rejected": 0}
    assert second == {"confirmed": 0, "rejected": 0}
    # The second sweep made no LLM calls (no proposed edges left).
    assert len(providers.llm.calls) == 0


def test_refine_skips_missing_or_stale_endpoints(tmp_path: Path) -> None:
    """Edges with a stale or missing endpoint record are skipped, never refined."""
    init_db(tmp_path / "test.db", embedding_dimension=DIM)

    with get_session() as session:
        a = _add_record(session, 1)
        b = _add_record(session, 2, status="stale")
        c_id = _add_record(session, 3).id
        stale_edge_id = _add_edge(session, a.id, b.id)

    # Orphan edge: raw sqlite3 connection with FK checks off (the ORM would
    # refuse to insert a Relationship pointing at a non-existent record).
    con = sqlite3.connect(tmp_path / "test.db")
    try:
        con.execute("PRAGMA foreign_keys=OFF")
        con.execute(
            "INSERT INTO relationships (source_record_id, target_record_id, type,"
            " justification, evidence_json, confidence, status, created_at)"
            " VALUES (999999, ?, 'related_to', 'orphan endpoint',"
            " NULL, 0.5, 'proposed', '2026-01-02T00:00:00+00:00')",
            (c_id,),
        )
        con.commit()
    finally:
        con.close()

    providers = _make_providers(json.dumps({"decision": "confirm", "reason": "ok"}))
    with get_session() as session:
        result = refine_relationships(session, providers)

    assert result == {"confirmed": 0, "rejected": 0}
    with get_session() as session:
        assert _get_edge(session, stale_edge_id).status == "proposed"
    # Neither edge reached the LLM.
    assert len(providers.llm.calls) == 0


def test_refine_llm_failure_does_not_abort_sweep(db: None) -> None:
    """A ProviderError from the LLM on one edge must not abort the rest of the sweep.

    The first refinement call raises; later calls return valid confirm JSON.
    The sweep must continue past the failed item and confirm a later edge —
    proving per-item LLM failure is contained (the "it never raises" contract).
    """
    llm = FlakyLLM(json.dumps({"decision": "confirm", "reason": "r"}))
    providers = Providers(
        llm=llm, vision=None, embedding=FakeEmbedding(), transcription=None
    )

    with get_session() as session:
        a = _add_record(session, 1)
        b = _add_record(session, 2)
        c = _add_record(session, 3)
        # Two proposed edges; the first (lowest id) hits the failing LLM call.
        _add_edge(session, a.id, b.id)
        edge2 = _add_edge(session, a.id, c.id)

    # No exception may propagate out of the sweep.
    with get_session() as session:
        result = refine_relationships(session, providers)

    # The sweep continued past the failed item: a later edge was confirmed.
    assert result["confirmed"] >= 1
    with get_session() as session:
        # The later edge (edge2) ended up confirmed, proving continuation.
        assert _get_edge(session, edge2).status == "confirmed"
