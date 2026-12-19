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

Tests for mediactl.semantic.discovery (phase 03, task 5): the bounded
collection-level sweep that groups non-stale records by shared event-type
entity and shared (date, location) pairs, then runs relationship validation on
each small group. No real AI — a FakeLLM returns fixed JSON."""
from __future__ import annotations

import json
from pathlib import Path

import pytest
from sqlmodel import Session, select

from mediactl.db.session import get_session, init_db
from mediactl.semantic.discovery import discover_relationships
from mediactl.semantic.models import (
    Entity,
    KnowledgeEntity,
    KnowledgeRecord,
    Relationship,
)
from mediactl.semantic.providers import Providers
from mediactl.semantic.providers.base import EmbeddingModel, LanguageModel


class FakeLLM(LanguageModel):
    """LanguageModel fake returning a fixed response; records the prompts."""

    name = "fake-llm"

    def __init__(self, response: str) -> None:
        self.response = response
        self.calls: list[tuple[str, str]] = []

    def complete(self, system: str, user: str) -> str:
        self.calls.append((system, user))
        return self.response


class FakeEmbedding(EmbeddingModel):
    """Minimal EmbeddingModel stub — discovery never calls it."""

    name = "fake-embed"

    def embed(self, texts: list[str]) -> list[list[float]]:
        return [[0.0] * 4 for _ in texts]


def _make_providers(llm_response: str) -> Providers:
    return Providers(
        llm=FakeLLM(llm_response), vision=None, embedding=FakeEmbedding(), transcription=None
    )


@pytest.fixture
def db(tmp_path: Path):
    """Fresh temp DB per test (no vec table needed for discovery)."""
    init_db(tmp_path / "test.db")


def _make_record(session: Session, n: int, status: str = "done") -> KnowledgeRecord:
    rec = KnowledgeRecord(
        knowledge_id=f"kn_test{n:016x}",
        sha256=f"{n:064x}",
        title=f"record {n}",
        status=status,
        processed_at="2026-12-09T00:00:00+00:00",
    )
    session.add(rec)
    session.commit()
    session.refresh(rec)
    return rec


def _link_event(session: Session, record_id: int, name: str = "Launch") -> None:
    """Link a record to an event-type Entity (upserting the entity)."""
    normalized = name.strip().lower()
    entity = session.exec(select(Entity).where(Entity.normalized_name == normalized)).first()
    if entity is None:
        entity = Entity(name=name, type="event", normalized_name=normalized)
        session.add(entity)
        session.flush()
    link = session.exec(
        select(KnowledgeEntity).where(
            KnowledgeEntity.record_id == record_id, KnowledgeEntity.entity_id == entity.id
        )
    ).first()
    if link is None:
        session.add(KnowledgeEntity(record_id=record_id, entity_id=entity.id))
    session.commit()


def _same_event_edge(session: Session, a_id: int, b_id: int) -> bool:
    """True if any same_event Relationship connects a_id and b_id (either direction)."""
    for r in session.exec(select(Relationship)).all():
        if r.type == "same_event" and {r.source_record_id, r.target_record_id} == {a_id, b_id}:
            return True
    return False


def test_discovery_links_shared_event_entity(db: None) -> None:
    """Two non-stale records sharing an event entity get a same_event edge."""
    with get_session() as session:
        rec_a = _make_record(session, 1)
        rec_b = _make_record(session, 2)
        a_id, b_id = rec_a.id, rec_b.id  # capture before the session closes
        _link_event(session, a_id)
        _link_event(session, b_id)

    proposal = json.dumps([
        {"target_knowledge_id": "kn_test0000000000000002",
         "type": "same_event", "justification": "Same launch event.", "confidence": 0.9},
    ])
    with get_session() as session:
        created = discover_relationships(session, _make_providers(proposal))

    assert created >= 1
    with get_session() as session:
        assert _same_event_edge(session, a_id, b_id)


def test_discovery_ignores_stale(db: None) -> None:
    """A stale record is excluded from grouping, so no edge is created."""
    with get_session() as session:
        rec_a = _make_record(session, 1)
        rec_b = _make_record(session, 2, status="stale")
        _link_event(session, rec_a.id)
        _link_event(session, rec_b.id)

    proposal = json.dumps([
        {"target_knowledge_id": "kn_test0000000000000002",
         "type": "same_event", "justification": "Same launch event.", "confidence": 0.9},
    ])
    with get_session() as session:
        created = discover_relationships(session, _make_providers(proposal))

    assert created == 0
    with get_session() as session:
        assert len(session.exec(select(Relationship)).all()) == 0


def test_discovery_is_idempotent(db: None) -> None:
    """A second sweep over the same data creates no new rows (dedupe)."""
    with get_session() as session:
        rec_a = _make_record(session, 1)
        rec_b = _make_record(session, 2)
        _link_event(session, rec_a.id)
        _link_event(session, rec_b.id)

    proposal = json.dumps([
        {"target_knowledge_id": "kn_test0000000000000002",
         "type": "same_event", "justification": "Same launch event.", "confidence": 0.9},
    ])
    with get_session() as session:
        first = discover_relationships(session, _make_providers(proposal))
    with get_session() as session:
        second = discover_relationships(session, _make_providers(proposal))

    assert first >= 1
    assert second == 0
