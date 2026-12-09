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

Tests for the phase-03 pipeline wiring (task 6): per processed asset, entity
resolution runs after persist and stages 6-7 retrieve + validate real candidates;
run_pipeline ends with one bounded discovery sweep. No real AI — a DualFakeLLM
branches on the system prompt (stage-4 analysis vs stage-7 relationships) and a
constant non-zero FakeEmbedding makes every record retrieve every other at cosine 1.0."""
from __future__ import annotations

import json
import re
from pathlib import Path

import pytest
from sqlmodel import Session, select

import mediactl.semantic.processors as processors
from mediactl.db.models import File
from mediactl.db.session import get_session, init_db
from mediactl.semantic.models import (
    Entity,
    KnowledgeEntity,
    Relationship,
)
from mediactl.semantic.providers import Providers
from mediactl.semantic.providers.base import EmbeddingModel, LanguageModel

DIM = 8


class DualFakeLLM(LanguageModel):
    """Branches on the system prompt.

    Stage 4 (analysis) uses a system prompt containing "media analysis engine";
    stage 7 (relationships) uses one containing "knowledge-graph assistant". For
    stage 7, when no fixed response is given it extracts a REAL candidate
    knowledge_id from the prompt (the first "- knowledge_id:" line after the
    "CANDIDATES:" marker) so the proposal always targets a retrieved candidate —
    order-robust, and it passes the fabrication guard. With no candidates it
    returns an empty array.
    """

    name = "fake-llm"

    def __init__(self, analysis_response: str, relationship_response: str | None = None) -> None:
        self.analysis_response = analysis_response
        self.relationship_response = relationship_response
        self.calls: list[tuple[str, str]] = []

    def complete(self, system: str, user: str) -> str:
        self.calls.append((system, user))
        if "knowledge-graph assistant" in system:  # stage-7 marker
            return self._stage7(user)
        return self.analysis_response  # stage-4 (media analysis engine)

    def _stage7(self, user: str) -> str:
        if self.relationship_response is not None:
            return self.relationship_response
        idx = user.find("CANDIDATES:")
        if idx == -1:
            return "[]"
        m = re.search(r"- knowledge_id: (kn_\S+)", user[idx:])
        if not m:
            return "[]"
        kid = m.group(1)
        return json.dumps([
            {"target_knowledge_id": kid, "type": "same_topic",
             "justification": "Shared topic.", "confidence": 0.8}
        ])


class FakeEmbedding(EmbeddingModel):
    """Constant NON-ZERO vector per text.

    CRITICAL: must be non-zero. cosine_similarity returns 0.0 for zero-norm
    vectors, which is below the default similarity_threshold (0.5) and would
    retrieve no candidates. A constant [1.0]*DIM gives cosine 1.0 between any two
    records, so every record retrieves every other (above threshold).
    """

    name = "fake-embed"
    dimension: int = DIM

    def embed(self, texts: list[str]) -> list[list[float]]:
        return [[1.0] * DIM for _ in texts]


def _make_providers(
    analysis_response: str, relationship_response: str | None = None
) -> Providers:
    return Providers(
        llm=DualFakeLLM(analysis_response, relationship_response),
        vision=None,
        embedding=FakeEmbedding(),
        transcription=None,
    )


def _sha256_hex(path: Path) -> str:
    """The sha256 of a file's current bytes (what dedupe would store)."""
    import hashlib

    return hashlib.sha256(path.read_bytes()).hexdigest()


def _add_file(session: Session, path: str, sha256: str | None = None) -> int:
    """Insert a File row and return its id (captured before the session closes)."""
    f = File(
        path=path,
        filename=Path(path).name,
        extension=Path(path).suffix.lstrip("."),
        size_bytes=100,
        sha256=sha256,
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


@pytest.fixture(autouse=True)
def _clean_registry(monkeypatch):
    """Give every test a fresh, empty processor registry."""
    monkeypatch.setattr(processors, "_REGISTRY", {})


@pytest.fixture
def db(tmp_path: Path):
    """Fresh temp DB per test, with the vec table at DIM dimensions."""
    init_db(tmp_path / "test.db", embedding_dimension=DIM)


def _register_text() -> None:
    """Register the real TextProcessor (the autouse fixture wiped the registry)."""
    from mediactl.semantic.processors.document import TextProcessor

    processors.register(TextProcessor)


def _entity_linked_records(session: Session, normalized_name: str) -> list[int]:
    """Record ids linked to the canonical entity with this normalized_name."""
    ent = session.exec(select(Entity).where(Entity.normalized_name == normalized_name)).first()
    if ent is None:
        return []
    links = session.exec(select(KnowledgeEntity).where(KnowledgeEntity.entity_id == ent.id)).all()
    return sorted(link.record_id for link in links)


ANALYSIS_ALICE = json.dumps({
    "title": "Doc",
    "summary": "About Alice and the project.",
    "topics": ["project"],
    "entities": [{"name": "Alice", "type": "person"}],
})

ANALYSIS_LAUNCH = json.dumps({
    "title": "Doc",
    "summary": "About the Launch event.",
    "topics": ["launch"],
    "entities": [{"name": "Launch", "type": "event"}],
})


def test_pipeline_creates_justified_edge_and_entities(db: None, tmp_path: Path) -> None:
    """Two related text files produce a justified edge and a shared canonical entity."""
    from mediactl.semantic.pipeline import run_pipeline

    _register_text()
    a = tmp_path / "a.txt"
    b = tmp_path / "b.txt"
    a.write_text("hello world", encoding="utf-8")
    b.write_text("goodbye moon", encoding="utf-8")

    with get_session() as session:
        _add_file(session, str(a), sha256=_sha256_hex(a))
        _add_file(session, str(b), sha256=_sha256_hex(b))

    # Default stage-7: extract a real candidate kid -> one justified edge.
    providers = _make_providers(ANALYSIS_ALICE)
    result = run_pipeline(get_session, providers)

    assert result == {"processed": 2, "skipped": 0, "failed": 0}
    with get_session() as session:
        rels = session.exec(select(Relationship)).all()
        assert len(rels) >= 1
        for r in rels:
            assert r.status == "proposed"
            assert r.justification and r.justification.strip()
        # Both records linked to the one canonical "alice" entity.
        assert len(_entity_linked_records(session, "alice")) == 2


def test_pipeline_no_edge_when_unrelated(db: None, tmp_path: Path) -> None:
    """An empty relationship array yields 0 Relationship rows (no fabrication)."""
    from mediactl.semantic.pipeline import run_pipeline

    _register_text()
    a = tmp_path / "a.txt"
    b = tmp_path / "b.txt"
    a.write_text("hello world", encoding="utf-8")
    b.write_text("goodbye moon", encoding="utf-8")

    with get_session() as session:
        _add_file(session, str(a), sha256=_sha256_hex(a))
        _add_file(session, str(b), sha256=_sha256_hex(b))

    # Stage-7 returns an empty array -> no per-asset edge; Alice is a person with
    # no dates/locations, so the discovery sweep forms no group either. 0 rows.
    providers = _make_providers(ANALYSIS_ALICE, relationship_response="[]")
    result = run_pipeline(get_session, providers)

    assert result == {"processed": 2, "skipped": 0, "failed": 0}
    with get_session() as session:
        assert len(session.exec(select(Relationship)).all()) == 0


def test_pipeline_discovery_runs(db: None, tmp_path: Path) -> None:
    """The final discovery sweep runs over a real group without breaking the run."""
    from mediactl.semantic.pipeline import run_pipeline

    _register_text()
    a = tmp_path / "a.txt"
    b = tmp_path / "b.txt"
    a.write_text("hello world", encoding="utf-8")
    b.write_text("goodbye moon", encoding="utf-8")

    with get_session() as session:
        _add_file(session, str(a), sha256=_sha256_hex(a))
        _add_file(session, str(b), sha256=_sha256_hex(b))

    # Shared event-type entity "Launch" gives the discovery sweep a group of 2.
    providers = _make_providers(ANALYSIS_LAUNCH)
    result = run_pipeline(get_session, providers)

    assert result == {"processed": 2, "skipped": 0, "failed": 0}
    with get_session() as session:
        assert len(session.exec(select(Relationship)).all()) >= 1
