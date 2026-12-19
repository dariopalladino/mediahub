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

Tests for mediactl.semantic.clustering (phase 05, task 2): the bounded,
fingerprint-idempotent sweep that groups semantically similar knowledge records
into clusters. No real AI — a FakeLLM branches on the "knowledge clustering
assistant" system-prompt marker and returns fixed JSON; its calls are counted."""
from __future__ import annotations

import json
import struct
from pathlib import Path

import pytest
from sqlalchemy import text
from sqlmodel import Session, select

from mediactl.db.session import get_session, init_db
from mediactl.semantic.clustering import MAX_CLUSTER_SIZE, cluster_records
from mediactl.semantic.models import (
    KnowledgeCluster,
    KnowledgeClusterMember,
    KnowledgeRecord,
    load_vec_extension,
)
from mediactl.semantic.providers import Providers
from mediactl.semantic.providers.base import EmbeddingModel, LanguageModel

DIM = 4


class FakeLLM(LanguageModel):
    """LanguageModel fake branching on the clustering marker; counts calls."""

    name = "fake-llm"

    def __init__(self, response: str) -> None:
        self.response = response
        self.calls: list[tuple[str, str]] = []

    def complete(self, system: str, user: str) -> str:
        self.calls.append((system, user))
        if "knowledge clustering assistant" in system:
            return self.response
        raise AssertionError(f"unexpected system prompt: {system!r}")


class FakeEmbedding(EmbeddingModel):
    """Minimal EmbeddingModel stub — clustering never calls it."""

    name = "fake-embed"
    dimension = DIM

    def embed(self, texts: list[str]) -> list[list[float]]:
        return [[0.1] * DIM for _ in texts]


def _make_providers(llm_response: str) -> Providers:
    return Providers(
        llm=FakeLLM(llm_response), vision=None, embedding=FakeEmbedding(), transcription=None
    )


@pytest.fixture
def db(tmp_path: Path):
    """Fresh temp DB per test, with the vec table at DIM dimensions."""
    init_db(tmp_path / "test.db", embedding_dimension=DIM)


def _insert_record(
    session: Session, sha256: str, vector: list[float], status: str = "done"
) -> int:
    rec = KnowledgeRecord(
        knowledge_id="kn_" + sha256[:16],
        sha256=sha256,
        title="t",
        status=status,
        processed_at="2026-01-01T00:00:00+00:00",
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


def _clusters(session: Session) -> list[KnowledgeCluster]:
    return session.exec(select(KnowledgeCluster)).all()


def _members(session: Session, cluster_id: int) -> list[int]:
    return [
        m.record_id
        for m in session.exec(
            select(KnowledgeClusterMember).where(KnowledgeClusterMember.cluster_id == cluster_id)
        ).all()
    ]


def test_cluster_groups_similar_records(db: None) -> None:
    """Two identical vectors cluster together; an orthogonal record stays out."""
    providers = _make_providers(json.dumps({"name": "Launch cluster", "summary": "About the launch."}))
    with get_session() as session:
        a = _insert_record(session, "a" * 64, [1.0, 0.0, 0.0, 0.0])
        b = _insert_record(session, "b" * 64, [1.0, 0.0, 0.0, 0.0])
        _insert_record(session, "c" * 64, [0.0, 1.0, 0.0, 0.0])
        created = cluster_records(session, providers)

    assert created == 1
    with get_session() as session:
        clusters = _clusters(session)
        assert len(clusters) == 1
        cluster = clusters[0]
        assert sorted(_members(session, cluster.id)) == sorted([a, b])
        assert cluster.name == "Launch cluster"
        assert cluster.summary == "About the launch."


def test_oversized_component_skipped(db: None) -> None:
    """A similarity component larger than MAX_CLUSTER_SIZE is skipped entirely."""
    assert MAX_CLUSTER_SIZE == 16
    providers = _make_providers(json.dumps({"name": "X", "summary": "Y"}))
    with get_session() as session:
        for i in range(MAX_CLUSTER_SIZE + 1):
            _insert_record(session, f"{i:02x}" + "f" * 62, [1.0, 0.0, 0.0, 0.0])
        created = cluster_records(session, providers)

    assert created == 0
    with get_session() as session:
        assert _clusters(session) == []
    # Review Focus #4: oversized components never reach the LLM.
    assert providers.llm.calls == []


def test_second_sweep_no_new_llm_calls(db: None) -> None:
    """A second sweep over unchanged records is a no-op (fingerprint idempotency)."""
    providers = _make_providers(json.dumps({"name": "Launch cluster", "summary": "About the launch."}))
    with get_session() as session:
        _insert_record(session, "a" * 64, [1.0, 0.0, 0.0, 0.0])
        _insert_record(session, "b" * 64, [1.0, 0.0, 0.0, 0.0])
        first = cluster_records(session, providers)

    assert first == 1
    calls_after_first = len(providers.llm.calls)
    with get_session() as session:
        second = cluster_records(session, providers)

    assert second == 0
    # Review Focus #5: fingerprint match -> zero additional LLM calls.
    assert len(providers.llm.calls) == calls_after_first
    with get_session() as session:
        assert len(_clusters(session)) == 1


def test_invalid_llm_json_cluster_persists_unnamed(db: None) -> None:
    """Schema-invalid LLM output leaves the cluster persisted with name=None."""
    providers = _make_providers("not json")
    with get_session() as session:
        _insert_record(session, "a" * 64, [1.0, 0.0, 0.0, 0.0])
        _insert_record(session, "b" * 64, [1.0, 0.0, 0.0, 0.0])
        created = cluster_records(session, providers)

    assert created == 1
    with get_session() as session:
        clusters = _clusters(session)
        assert len(clusters) == 1
        assert clusters[0].name is None


def test_stale_records_excluded(db: None) -> None:
    """A stale record never joins a cluster; a lone member forms no cluster."""
    providers = _make_providers(json.dumps({"name": "X", "summary": "Y"}))
    with get_session() as session:
        _insert_record(session, "a" * 64, [1.0, 0.0, 0.0, 0.0])
        _insert_record(session, "b" * 64, [1.0, 0.0, 0.0, 0.0], status="stale")
        created = cluster_records(session, providers)

    assert created == 0
    with get_session() as session:
        assert _clusters(session) == []
