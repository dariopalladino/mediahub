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

Entity resolution tests (phase 03): canonicalization of named entities
across knowledge records and record<->entity links.
"""
from __future__ import annotations

from pathlib import Path

import pytest
from sqlmodel import Session, select

from mediactl.db.session import get_session, init_db
from mediactl.semantic.entities import normalize_name, resolve_entities
from mediactl.semantic.models import Entity, KnowledgeEntity, KnowledgeRecord
from mediactl.semantic.schemas import EntityMention


@pytest.fixture
def db(tmp_path: Path):
    """Fresh temp DB per test (no vec table needed for entity resolution)."""
    init_db(tmp_path / "test.db")


def _make_record(session: Session, n: int) -> int:
    """Insert a minimal KnowledgeRecord and return its id."""
    rec = KnowledgeRecord(
        knowledge_id=f"kn_test{n:016x}",
        sha256=f"{n:064x}",
        status="done",
        processed_at="2026-12-09T00:00:00+00:00",
    )
    session.add(rec)
    session.commit()
    session.refresh(rec)
    return rec.id


def _link_count(session: Session, record_id: int) -> int:
    return len(
        session.exec(select(KnowledgeEntity).where(KnowledgeEntity.record_id == record_id)).all()
    )


def test_normalize_name():
    assert normalize_name("  Alice ") == "alice"
    assert normalize_name("ALICE") == "alice"


def test_resolve_collapses_case_and_whitespace(db: None):
    """'Alice', 'alice ', and 'ALICE' collapse to one canonical entity."""
    with get_session() as session:
        record_id = _make_record(session, 1)

    entities = [{"name": "Alice"}, {"name": "alice "}, {"name": "ALICE"}]
    with get_session() as session:
        count = resolve_entities(session, record_id, entities)

    assert count == 1
    with get_session() as session:
        ents = session.exec(select(Entity)).all()
        assert len(ents) == 1
        assert ents[0].normalized_name == "alice"
        assert _link_count(session, record_id) == 1


def test_resolve_distinct_names_stay_separate(db: None):
    """'Alice' and 'Alicia' are different entities."""
    with get_session() as session:
        record_id = _make_record(session, 1)

    entities = [{"name": "Alice"}, {"name": "Alicia"}]
    with get_session() as session:
        count = resolve_entities(session, record_id, entities)

    assert count == 2
    with get_session() as session:
        assert len(session.exec(select(Entity)).all()) == 2


def test_resolve_is_idempotent(db: None):
    """Calling resolve_entities twice does not duplicate entities or links."""
    with get_session() as session:
        record_id = _make_record(session, 1)

    entities = [{"name": "Alice"}, {"name": "Bob"}]
    with get_session() as session:
        resolve_entities(session, record_id, entities)
    with get_session() as session:
        count = resolve_entities(session, record_id, entities)

    assert count == 2
    with get_session() as session:
        assert len(session.exec(select(Entity)).all()) == 2
        assert _link_count(session, record_id) == 2


def test_resolve_links_across_records(db: None):
    """Two records mentioning the same entity share one canonical Entity."""
    with get_session() as session:
        record_a = _make_record(session, 1)
        record_b = _make_record(session, 2)

    # Record A gets dict mentions; record B gets EntityMention objects —
    # both input shapes must resolve to the same canonical entity.
    with get_session() as session:
        assert resolve_entities(session, record_a, [{"name": "Alice"}]) == 1
    with get_session() as session:
        assert resolve_entities(session, record_b, [EntityMention(name="alice")]) == 1

    with get_session() as session:
        ents = session.exec(select(Entity)).all()
        assert len(ents) == 1
        links_a = session.exec(
            select(KnowledgeEntity).where(KnowledgeEntity.record_id == record_a)
        ).all()
        links_b = session.exec(
            select(KnowledgeEntity).where(KnowledgeEntity.record_id == record_b)
        ).all()
        assert len(links_a) == 1 and links_a[0].entity_id == ents[0].id
        assert len(links_b) == 1 and links_b[0].entity_id == ents[0].id
