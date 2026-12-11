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

Tests for the phase-04 read-only semantic query layer (task 1): stats, listing,
record detail, related files, entity/topic lookup, and bounded graph traversal.
Seeding mirrors tests/test_semantic_phase03_pipeline.py (init_db + get_session)."""
from __future__ import annotations

import json
from pathlib import Path

import pytest
from sqlmodel import Session

from mediactl.db.models import File
from mediactl.db.session import get_session, init_db
from mediactl.semantic.models import (
    Entity,
    KnowledgeEntity,
    KnowledgeFile,
    KnowledgeRecord,
    Relationship,
)

DIM = 8


@pytest.fixture
def db(tmp_path: Path):
    """Fresh temp DB per test, with the vec table at DIM dimensions."""
    init_db(tmp_path / "test.db", embedding_dimension=DIM)


def _add_file(session: Session, path: str) -> int:
    """Insert a File row and return its id (captured before the session closes)."""
    f = File(
        path=path,
        filename=Path(path).name,
        extension=Path(path).suffix.lstrip("."),
        size_bytes=100,
        sha256=None,
        md5=None,
        first_seen_at="2020-01-01T00:00:00+00:00",
        last_seen_at="2020-01-01T00:00:00+00:00",
        indexed_at="2020-01-01T00:00:00+00:00",
        created_at="2020-01-01T00:00:00+00:00",
        scan_status="indexed",
    )
    session.add(f)
    session.commit()
    session.refresh(f)
    return f.id


def _add_record(
    session: Session,
    knowledge_id: str,
    sha256: str,
    *,
    title: str,
    summary: str,
    topics: list[str] | None,
    entities_json: str | None,
    processed_at: str,
    status: str = "done",
) -> int:
    """Insert a KnowledgeRecord and return its id."""
    rec = KnowledgeRecord(
        knowledge_id=knowledge_id,
        sha256=sha256,
        title=title,
        description=None,
        summary=summary,
        topics=json.dumps(topics) if topics is not None else None,
        entities_json=entities_json,
        dates_json=None,
        locations_json=None,
        model_name="fake",
        processor_version=None,
        status=status,
        processed_at=processed_at,
    )
    session.add(rec)
    session.commit()
    session.refresh(rec)
    return rec.id


@pytest.fixture
def seeded(db: None) -> dict[str, int]:
    """Seed 3 records (A/B share entity Alice + topic project; C has launch),
    one A->B relationship, and files for A and B (none for C)."""
    with get_session() as session:
        a = _add_record(
            session, "kn_aaa", "a" * 64,
            title="Record A", summary="About Alice and the project.",
            topics=["project"],
            entities_json=json.dumps([{"name": "Alice", "type": "person"}]),
            processed_at="2026-01-01T00:00:00+00:00",
        )
        b = _add_record(
            session, "kn_bbb", "b" * 64,
            title="Record B", summary="More about Alice.",
            topics=["project"],
            entities_json=json.dumps([{"name": "Alice", "type": "person"}]),
            processed_at="2026-01-02T00:00:00+00:00",
        )
        c = _add_record(
            session, "kn_ccc", "c" * 64,
            title="Record C", summary="About the launch.",
            topics=["launch"], entities_json=None,
            processed_at="2026-01-03T00:00:00+00:00",
        )

        ent = Entity(name="Alice", type="person", normalized_name="alice")
        session.add(ent)
        session.commit()
        session.refresh(ent)
        session.add(KnowledgeEntity(record_id=a, entity_id=ent.id))
        session.add(KnowledgeEntity(record_id=b, entity_id=ent.id))

        session.add(
            Relationship(
                source_record_id=a, target_record_id=b, type="same_topic",
                justification="Shared topic.", confidence=0.8, status="confirmed",
                created_at="2026-01-03T00:00:00+00:00",
            )
        )

        fa = _add_file(session, "/tmp/a.txt")
        fb = _add_file(session, "/tmp/b.txt")
        session.add(KnowledgeFile(file_id=fa, record_id=a))
        session.add(KnowledgeFile(file_id=fb, record_id=b))
        session.commit()

    return {"a": a, "b": b, "c": c}


def test_knowledge_stats_counts(db: None, seeded: dict[str, int]) -> None:
    from mediactl.semantic import query

    with get_session() as session:
        stats = query.knowledge_stats(session)
    assert stats["records"] == 3
    assert stats["active_records"] == 3
    assert stats["stale_records"] == 0
    assert stats["entities"] >= 1
    assert stats["relationships"] == 1
    assert stats["topics"] == 2


def test_list_records_newest_first_and_paged(db: None, seeded: dict[str, int]) -> None:
    from mediactl.semantic import query

    with get_session() as session:
        page1 = query.list_knowledge_records(session, limit=2)
        page2 = query.list_knowledge_records(session, limit=2, offset=2)

    assert [r["knowledge_id"] for r in page1] == ["kn_ccc", "kn_bbb"]
    assert [r["knowledge_id"] for r in page2] == ["kn_aaa"]
    assert set(page1[0]) >= {"knowledge_id", "title", "summary", "topics", "status", "processed_at"}


def test_get_record_includes_entities_and_files(db: None, seeded: dict[str, int]) -> None:
    from mediactl.semantic import query

    with get_session() as session:
        rec = query.get_knowledge_record(session, "kn_aaa")

    assert rec is not None
    assert {"name": "Alice", "type": "person"} in rec["entities"]
    assert [f["path"] for f in rec["files"]] == ["/tmp/a.txt"]
    assert rec["topics"] == ["project"]


def test_get_record_unknown_returns_none(db: None, seeded: dict[str, int]) -> None:
    from mediactl.semantic import query

    with get_session() as session:
        assert query.get_knowledge_record(session, "kn_missing") is None


def test_get_related_files_either_direction(db: None, seeded: dict[str, int]) -> None:
    from mediactl.semantic import query

    with get_session() as session:
        a_rels = query.get_related_files(session, "kn_aaa")
        b_rels = query.get_related_files(session, "kn_bbb")

    assert [r["knowledge_id"] for r in a_rels] == ["kn_bbb"]
    assert a_rels[0]["type"] == "same_topic"
    assert a_rels[0]["confidence"] == 0.8
    # Symmetric: B sees A through the same edge (stored A->B).
    assert [r["knowledge_id"] for r in b_rels] == ["kn_aaa"]
    assert [f["path"] for f in b_rels[0]["files"]] == ["/tmp/a.txt"]


def test_find_by_entity_case_insensitive(db: None, seeded: dict[str, int]) -> None:
    from mediactl.semantic import query

    with get_session() as session:
        found = query.find_by_entity(session, "ALICE")

    assert {r["knowledge_id"] for r in found} == {"kn_aaa", "kn_bbb"}
    assert all("title" in r and "summary" in r for r in found)


def test_find_by_topic_exact_element_not_substring(db: None, seeded: dict[str, int]) -> None:
    from mediactl.semantic import query

    with get_session() as session:
        partial = query.find_by_topic(session, "la")
        exact = query.find_by_topic(session, "launch")

    assert partial == []  # whole-element match only — no substring hits
    assert [r["knowledge_id"] for r in exact] == ["kn_ccc"]


def test_traverse_graph_depth1(db: None, seeded: dict[str, int]) -> None:
    from mediactl.semantic import query

    with get_session() as session:
        d1 = query.traverse_knowledge_graph(session, "kn_aaa", depth=1)
        d2 = query.traverse_knowledge_graph(session, "kn_aaa", depth=2)

    assert {n["knowledge_id"] for n in d1["nodes"]} == {"kn_aaa", "kn_bbb"}
    assert len(d1["edges"]) == 1
    edge = d1["edges"][0]
    assert {edge["source"], edge["target"]} == {"kn_aaa", "kn_bbb"}
    assert edge["type"] == "same_topic" and edge["confidence"] == 0.8
    # No deeper path exists: depth=2 yields the same graph.
    assert {n["knowledge_id"] for n in d2["nodes"]} == {"kn_aaa", "kn_bbb"}
    assert len(d2["edges"]) == 1

    with get_session() as session:
        unknown = query.traverse_knowledge_graph(session, "kn_missing")
    assert unknown == {"nodes": [], "edges": []}


def test_files_for_records_maps_and_empty(db: None, seeded: dict[str, int]) -> None:
    from mediactl.semantic import query

    with get_session() as session:
        mapping = query.files_for_records(session, [seeded["a"], seeded["c"]])

    assert set(mapping) == {seeded["a"], seeded["c"]}
    assert [f["path"] for f in mapping[seeded["a"]]] == ["/tmp/a.txt"]
    assert mapping[seeded["c"]] == []


def test_get_related_files_excludes_rejected_edge(db: None) -> None:
    """A rejected edge between two records is NOT surfaced by get_related_files."""
    from mediactl.semantic import query

    with get_session() as session:
        a = _add_record(
            session, "kn_aaa", "a" * 64, title="Record A", summary="s.",
            topics=["project"], entities_json=None,
            processed_at="2026-01-01T00:00:00+00:00",
        )
        b = _add_record(
            session, "kn_bbb", "b" * 64, title="Record B", summary="s.",
            topics=["project"], entities_json=None,
            processed_at="2026-01-02T00:00:00+00:00",
        )
        session.add(
            Relationship(
                source_record_id=a, target_record_id=b, type="same_topic",
                justification="Rejected by refinement.", confidence=0.8,
                status="rejected", created_at="2026-01-03T00:00:00+00:00",
            )
        )
        session.commit()

    with get_session() as session:
        a_rels = query.get_related_files(session, "kn_aaa")
        b_rels = query.get_related_files(session, "kn_bbb")

    # The rejected edge is not active: neither endpoint sees the other.
    assert a_rels == []
    assert b_rels == []


def test_get_related_files_excludes_stale_endpoint(db: None) -> None:
    """An edge from a record to a STALE record is NOT surfaced by get_related_files."""
    from mediactl.semantic import query

    with get_session() as session:
        a = _add_record(
            session, "kn_aaa", "a" * 64, title="Record A", summary="s.",
            topics=["project"], entities_json=None,
            processed_at="2026-01-01T00:00:00+00:00",
        )
        b = _add_record(
            session, "kn_bbb", "b" * 64, title="Record B", summary="s.",
            topics=["project"], entities_json=None,
            processed_at="2026-01-02T00:00:00+00:00", status="stale",
        )
        session.add(
            Relationship(
                source_record_id=a, target_record_id=b, type="same_topic",
                justification="Confirmed.", confidence=0.8, status="confirmed",
                created_at="2026-01-03T00:00:00+00:00",
            )
        )
        session.commit()

    with get_session() as session:
        a_rels = query.get_related_files(session, "kn_aaa")

    # The other endpoint (B) is stale: the edge is not active, so A sees nothing.
    assert a_rels == []


def test_traverse_graph_excludes_rejected_and_stale(db: None) -> None:
    """traverse_knowledge_graph skips rejected edges and stale-endpoint edges."""
    from mediactl.semantic import query

    with get_session() as session:
        a = _add_record(
            session, "kn_aaa", "a" * 64, title="Record A", summary="s.",
            topics=["project"], entities_json=None,
            processed_at="2026-01-01T00:00:00+00:00",
        )
        b = _add_record(
            session, "kn_bbb", "b" * 64, title="Record B", summary="s.",
            topics=["project"], entities_json=None,
            processed_at="2026-01-02T00:00:00+00:00",
        )
        c = _add_record(
            session, "kn_ccc", "c" * 64, title="Record C", summary="s.",
            topics=["project"], entities_json=None,
            processed_at="2026-01-03T00:00:00+00:00", status="stale",
        )
        # A->B rejected, A->C confirmed but C is stale: neither edge is active.
        session.add(
            Relationship(
                source_record_id=a, target_record_id=b, type="same_topic",
                justification="Rejected.", confidence=0.8, status="rejected",
                created_at="2026-01-03T00:00:00+00:00",
            )
        )
        session.add(
            Relationship(
                source_record_id=a, target_record_id=c, type="same_topic",
                justification="Confirmed.", confidence=0.8, status="confirmed",
                created_at="2026-01-03T00:00:00+00:00",
            )
        )
        session.commit()

    with get_session() as session:
        graph = query.traverse_knowledge_graph(session, "kn_aaa", depth=1)

    # Only the start node remains; both edges are inactive.
    assert {n["knowledge_id"] for n in graph["nodes"]} == {"kn_aaa"}
    assert graph["edges"] == []
