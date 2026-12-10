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

Tests for the phase-04 MCP semantic tools (task 2): seven read-only tools
exposing the knowledge base. Tools are called directly as plain functions —
no subprocess/transport (matches how tests/test_mcp_server.py exercises
_resolve_db_path). Module globals (_db_path, _cfg, _embedding_override) are
set via monkeypatch. Seeding mirrors tests/test_semantic_query.py; the vec
rows are inserted with a constant non-zero [1.0]*DIM embedding (same trick as
the phase-03 pipeline test — zero vectors give cosine 0.0 and retrieve
nothing).
"""
from __future__ import annotations

import json
import struct
from pathlib import Path

import pytest
from sqlalchemy import text
from sqlmodel import Session

import mediactl.mcp_server as mcp_server
from mediactl.config import Config, SemanticConfig
from mediactl.db.models import File
from mediactl.db.session import get_session, init_db
from mediactl.mcp_server import (
    mediahub_find_by_topic,
    mediahub_get_knowledge_record,
    mediahub_get_knowledge_stats,
    mediahub_semantic_search,
    mediahub_traverse_knowledge_graph,
)
from mediactl.semantic.models import (
    Entity,
    KnowledgeEntity,
    KnowledgeFile,
    KnowledgeRecord,
    Relationship,
)
from mediactl.semantic.providers.base import EmbeddingModel, ProviderError

DIM = 8


class FakeEmbedding(EmbeddingModel):
    """Constant NON-ZERO vector per text.

    Must be non-zero: cosine_similarity returns 0.0 for zero-norm vectors,
    which would retrieve nothing. A constant [1.0]*DIM gives cosine 1.0
    between the query and every stored record, so all records are retrieved.
    """

    name = "fake-embed"
    dimension: int = DIM

    def embed(self, texts: list[str]) -> list[list[float]]:
        return [[1.0] * DIM for _ in texts]


@pytest.fixture(autouse=True)
def _reset_globals(monkeypatch: pytest.MonkeyPatch):
    """Every test starts with a clean _cfg / _embedding_override."""
    monkeypatch.setattr(mcp_server, "_cfg", None)
    monkeypatch.setattr(mcp_server, "_embedding_override", None)


@pytest.fixture
def db(tmp_path: Path, monkeypatch: pytest.MonkeyPatch):
    """Fresh temp DB per test, with the vec table at DIM dimensions."""
    init_db(tmp_path / "test.db", embedding_dimension=DIM)
    monkeypatch.setattr(mcp_server, "_db_path", tmp_path / "test.db")


def _add_file(session: Session, path: str) -> int:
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
) -> int:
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
        status="done",
        processed_at=processed_at,
    )
    session.add(rec)
    session.commit()
    session.refresh(rec)
    return rec.id


def _add_vec_row(session: Session, record_id: int) -> None:
    """Insert a vec_knowledge row (rowid = record.id, constant [1.0]*DIM)."""
    from mediactl.semantic.models import load_vec_extension

    load_vec_extension(session.connection().connection.dbapi_connection)
    blob = struct.pack(f"<{DIM}f", *([1.0] * DIM))
    session.execute(
        text("INSERT INTO vec_knowledge (rowid, embedding) VALUES (:rid, :emb)"),
        {"rid": record_id, "emb": blob},
    )


@pytest.fixture
def seeded(db: None) -> dict[str, int]:
    """Seed 3 records (A/B share entity Alice + topic project; C has launch),
    one A->B relationship, files for A and B (none for C), and a vec row per
    record so semantic search has something to retrieve."""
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

        for rid in (a, b, c):
            _add_vec_row(session, rid)
        session.commit()

    return {"a": a, "b": b, "c": c}


def test_get_knowledge_stats_tool(db: None, seeded: dict[str, int]) -> None:
    result = mediahub_get_knowledge_stats()
    data = json.loads(result)
    assert data["records"] == 3


def test_get_record_tool_and_missing(db: None, seeded: dict[str, int]) -> None:
    known = json.loads(mediahub_get_knowledge_record("kn_aaa"))
    assert known["knowledge_id"] == "kn_aaa"
    assert {"name": "Alice", "type": "person"} in known["entities"]

    missing = json.loads(mediahub_get_knowledge_record("kn_missing"))
    assert "error" in missing


def test_find_by_topic_tool(db: None, seeded: dict[str, int]) -> None:
    hit = json.loads(mediahub_find_by_topic("launch"))
    assert [r["knowledge_id"] for r in hit] == ["kn_ccc"]

    # Whole-element match only: "la" must not match the topic "launch".
    miss = json.loads(mediahub_find_by_topic("la"))
    assert miss == []


def test_traverse_tool(db: None, seeded: dict[str, int]) -> None:
    data = json.loads(mediahub_traverse_knowledge_graph("kn_aaa"))
    node_ids = {n["knowledge_id"] for n in data["nodes"]}
    assert "kn_bbb" in node_ids
    assert len(data["edges"]) == 1


def test_semantic_search_with_embedding(db: None, seeded: dict[str, int]) -> None:
    monkeypatch = pytest.MonkeyPatch()
    monkeypatch.setattr(mcp_server, "_embedding_override", FakeEmbedding())
    try:
        data = json.loads(mediahub_semantic_search("anything"))
    finally:
        monkeypatch.undo()

    assert data["results"], "expected non-empty results"
    for r in data["results"]:
        assert "knowledge_id" in r and "similarity" in r


def test_semantic_search_disabled_returns_clean_error(db: None, seeded: dict[str, int]) -> None:
    # Semantic disabled + no embedding override -> build_providers raises
    # ConfigError, which the tool must surface as a clean JSON error (no raise).
    monkeypatch = pytest.MonkeyPatch()
    monkeypatch.setattr(
        mcp_server, "_cfg", Config(semantic=SemanticConfig(enabled=False))
    )
    try:
        data = json.loads(mediahub_semantic_search("anything"))
    finally:
        monkeypatch.undo()

    assert "error" in data


class FailingEmbedding(EmbeddingModel):
    """Provider builds fine but the backend is down: .embed() raises ProviderError."""

    name = "failing-embed"
    dimension: int = DIM

    def embed(self, texts: list[str]) -> list[list[float]]:
        raise ProviderError("embedding backend unavailable (connection refused)")


def test_semantic_search_backend_down_returns_clean_error(
    db: None, seeded: dict[str, int], monkeypatch: pytest.MonkeyPatch
) -> None:
    # Provider builds fine (override set) but the local model backend is down at
    # call time -> ProviderError must surface as a clean JSON error, not escape.
    monkeypatch.setattr(mcp_server, "_embedding_override", FailingEmbedding())
    data = json.loads(mediahub_semantic_search("anything"))
    assert "error" in data
