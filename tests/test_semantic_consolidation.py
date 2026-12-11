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

Tests for mediactl.semantic.consolidation (phase 05, task 4): the bounded
collection-level sweep with two halves — a mechanical staleness sync (no LLM)
that marks records stale when no linked file supports them, and an insight
synthesis pass that has the LLM write one insight per cluster. No real AI — a
FakeLLM branches on the "knowledge consolidation assistant" system-prompt
marker and returns fixed JSON.

Seeding mirrors tests/test_semantic_refinement.py (init_db with DIM=8,
_add_record-style helpers) plus File / SemanticAssetState rows and direct
KnowledgeCluster inserts.
"""
from __future__ import annotations

import hashlib
import json
from pathlib import Path

import pytest
from sqlmodel import Session

from mediactl.db.models import File
from mediactl.db.session import get_session, init_db
from mediactl.semantic.consolidation import consolidate_insights, sync_staleness
from mediactl.semantic.models import (
    KnowledgeCluster,
    KnowledgeClusterMember,
    KnowledgeFile,
    KnowledgeRecord,
    SemanticAssetState,
)
from mediactl.semantic.providers import Providers
from mediactl.semantic.providers.base import EmbeddingModel, LanguageModel, ProviderError

DIM = 8


class FakeLLM(LanguageModel):
    """LanguageModel fake branching on the consolidation marker; records prompts."""

    name = "fake-llm"

    def __init__(self, response: str) -> None:
        self.response = response
        self.calls: list[tuple[str, str]] = []

    def complete(self, system: str, user: str) -> str:
        self.calls.append((system, user))
        if "knowledge consolidation assistant" in system:
            return self.response
        return "{}"


class FlakyLLM(LanguageModel):
    """LanguageModel fake that raises ProviderError on its FIRST consolidation call.

    Mirrors FakeLLM's branching but fails once (simulating a transient backend
    error mid-sweep) and returns valid insight JSON on every later consolidation
    call. Used to prove a per-item LLM failure does not abort the sweep.
    """

    name = "flaky-llm"

    def __init__(self, response: str) -> None:
        self.response = response
        self.calls: list[tuple[str, str]] = []

    def complete(self, system: str, user: str) -> str:
        self.calls.append((system, user))
        if "knowledge consolidation assistant" in system:
            if len(self.calls) == 1:
                raise ProviderError("simulated backend failure")
            return self.response
        return "{}"


class FakeEmbedding(EmbeddingModel):
    """Minimal EmbeddingModel stub — consolidation never calls it."""

    name = "fake-embed"

    def embed(self, texts: list[str]) -> list[list[float]]:
        return [[0.1] * DIM for _ in texts]


def _make_providers(llm_response: str) -> Providers:
    return Providers(
        llm=FakeLLM(llm_response), vision=None, embedding=FakeEmbedding(), transcription=None
    )


@pytest.fixture
def db(tmp_path: Path):
    """Fresh temp DB per test (DIM=8 vec table, mirroring the refinement tests)."""
    init_db(tmp_path / "test.db", embedding_dimension=DIM)


def _add_file(
    session: Session, path: str, *, sha256: str | None = None, md5: str | None = None
) -> int:
    """Insert a File row and return its id."""
    f = File(
        path=path,
        filename=Path(path).name,
        extension=Path(path).suffix.lstrip("."),
        size_bytes=100,
        sha256=sha256,
        md5=md5,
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


def _add_state(
    session: Session,
    file_id: int,
    record_id: int | None,
    *,
    status: str = "done",
    last_hash: str | None = None,
) -> None:
    """Insert a SemanticAssetState row for one file."""
    state = SemanticAssetState(
        file_id=file_id,
        record_id=record_id,
        status=status,
        last_hash=last_hash,
        error=None,
        updated_at="2026-01-01T00:00:00+00:00",
    )
    session.add(state)
    session.commit()


def _link(session: Session, file_id: int, record_id: int) -> None:
    """Link a File to its KnowledgeRecord."""
    session.add(KnowledgeFile(file_id=file_id, record_id=record_id))
    session.commit()


def _add_cluster(session: Session, record_ids: list[int]) -> int:
    """Insert a KnowledgeCluster with the given members and return its id.

    The fingerprint mirrors the real one: sha256 hex of the sorted member
    record ids joined by ",".
    """
    fingerprint = hashlib.sha256(
        ",".join(str(r) for r in sorted(record_ids)).encode()
    ).hexdigest()
    cluster = KnowledgeCluster(
        fingerprint=fingerprint,
        name=None,
        summary=None,
        insight=None,
        insight_confidence=None,
        created_at="2026-01-03T00:00:00+00:00",
    )
    session.add(cluster)
    session.commit()
    session.refresh(cluster)
    for record_id in record_ids:
        session.add(KnowledgeClusterMember(cluster_id=cluster.id, record_id=record_id))
    session.commit()
    return cluster.id


def _get_record(session: Session, record_id: int) -> KnowledgeRecord:
    rec = session.get(KnowledgeRecord, record_id)
    assert rec is not None
    return rec


def _get_cluster(session: Session, cluster_id: int) -> KnowledgeCluster:
    cluster = session.get(KnowledgeCluster, cluster_id)
    assert cluster is not None
    return cluster


def test_sync_keeps_record_with_unchanged_file(db: None) -> None:
    """A record whose linked file is done with last_hash == File.sha256 stays done."""
    with get_session() as session:
        rec = _add_record(session, 1)
        record_id = rec.id
        file_id = _add_file(session, "/tmp/a.txt", sha256="a" * 64)
        _add_state(session, file_id, record_id, status="done", last_hash="a" * 64)
        _link(session, file_id, record_id)

    with get_session() as session:
        marked = sync_staleness(session)

    assert marked == 0
    with get_session() as session:
        assert _get_record(session, record_id).status == "done"


def test_sync_stales_record_when_file_changed(db: None) -> None:
    """A re-scan that changes File.sha256 leaves the record unsupported -> stale."""
    with get_session() as session:
        rec = _add_record(session, 1)
        record_id = rec.id
        file_id = _add_file(session, "/tmp/a.txt", sha256="a" * 64)
        _add_state(session, file_id, record_id, status="done", last_hash="a" * 64)
        _link(session, file_id, record_id)

    # Simulate a re-scan of changed content: the file's hash moved on.
    with get_session() as session:
        f = session.get(File, file_id)
        assert f is not None
        f.sha256 = "b" * 64
        session.commit()

    with get_session() as session:
        marked = sync_staleness(session)

    assert marked == 1
    with get_session() as session:
        assert _get_record(session, record_id).status == "stale"


def test_sync_keeps_record_with_any_unchanged_duplicate(db: None) -> None:
    """Two linked files, one changed and one unchanged: the record stays done."""
    with get_session() as session:
        rec = _add_record(session, 1)
        record_id = rec.id
        changed_id = _add_file(session, "/tmp/changed.txt", sha256="a" * 64)
        unchanged_id = _add_file(session, "/tmp/unchanged.txt", sha256="c" * 64)
        _add_state(session, changed_id, record_id, status="done", last_hash="a" * 64)
        _add_state(session, unchanged_id, record_id, status="done", last_hash="c" * 64)
        _link(session, changed_id, record_id)
        _link(session, unchanged_id, record_id)

    # The first file's content changed; the duplicate still matches.
    with get_session() as session:
        f = session.get(File, changed_id)
        assert f is not None
        f.sha256 = "d" * 64
        session.commit()

    with get_session() as session:
        marked = sync_staleness(session)

    assert marked == 0
    with get_session() as session:
        assert _get_record(session, record_id).status == "done"


def test_sync_unverifiable_file_supports(db: None) -> None:
    """A file with no index hash at all (sha256=None, md5=None) supports its record."""
    with get_session() as session:
        rec = _add_record(session, 1)
        record_id = rec.id
        file_id = _add_file(session, "/tmp/nohash.txt", sha256=None, md5=None)
        _link(session, file_id, record_id)

    with get_session() as session:
        marked = sync_staleness(session)

    assert marked == 0
    with get_session() as session:
        assert _get_record(session, record_id).status == "done"


def test_insight_synthesized_for_new_cluster(db: None) -> None:
    """A cluster with insight=None and >= 2 members gets one LLM-synthesized insight."""
    providers = _make_providers(
        json.dumps({"insight": "Both records cover the same product launch.", "confidence": 0.85})
    )

    with get_session() as session:
        a = _add_record(session, 1)
        b = _add_record(session, 2)
        cluster_id = _add_cluster(session, [a.id, b.id])

    with get_session() as session:
        count = consolidate_insights(session, providers)

    assert count == 1
    with get_session() as session:
        cluster = _get_cluster(session, cluster_id)
    assert cluster.insight == "Both records cover the same product launch."
    assert cluster.insight_confidence == 0.85


def test_insight_idempotent(db: None) -> None:
    """A second sweep over an already-synthesized cluster makes no LLM calls."""
    llm_response = json.dumps({"insight": "ok", "confidence": 0.5})

    with get_session() as session:
        a = _add_record(session, 1)
        b = _add_record(session, 2)
        _add_cluster(session, [a.id, b.id])

    with get_session() as session:
        first = consolidate_insights(session, _make_providers(llm_response))

    providers = _make_providers(llm_response)
    with get_session() as session:
        second = consolidate_insights(session, providers)

    assert first == 1
    assert second == 0
    # The second sweep made no LLM calls (no insight-less clusters left).
    assert len(providers.llm.calls) == 0


def test_insight_invalid_json_leaves_none(db: None) -> None:
    """Garbage LLM output leaves the cluster's insight None; no exception raised."""
    providers = _make_providers("not json at all")

    with get_session() as session:
        a = _add_record(session, 1)
        b = _add_record(session, 2)
        cluster_id = _add_cluster(session, [a.id, b.id])

    with get_session() as session:
        count = consolidate_insights(session, providers)

    assert count == 0
    with get_session() as session:
        cluster = _get_cluster(session, cluster_id)
    assert cluster.insight is None
    assert cluster.insight_confidence is None


def test_insight_llm_failure_does_not_abort_sweep(db: None) -> None:
    """A ProviderError from the LLM on one cluster must not abort the rest of the sweep.

    The first consolidation call raises; later calls return valid insight JSON.
    The sweep must continue past the failed cluster and synthesize an insight for
    a later one — proving per-item LLM failure is contained ("it never raises").
    """
    llm = FlakyLLM(json.dumps({"insight": "i", "confidence": 0.9}))
    providers = Providers(
        llm=llm, vision=None, embedding=FakeEmbedding(), transcription=None
    )

    with get_session() as session:
        a = _add_record(session, 1)
        b = _add_record(session, 2)
        c = _add_record(session, 3)
        d = _add_record(session, 4)
        # Two insight-less clusters; the first (lowest id) hits the failing call.
        _add_cluster(session, [a.id, b.id])
        cluster2 = _add_cluster(session, [c.id, d.id])

    # No exception may propagate out of the sweep.
    with get_session() as session:
        count = consolidate_insights(session, providers)

    # The sweep continued past the failed cluster: a later one got an insight.
    assert count >= 1
    with get_session() as session:
        # The later cluster (cluster2) has a non-None insight, proving continuation.
        assert _get_cluster(session, cluster2).insight is not None
