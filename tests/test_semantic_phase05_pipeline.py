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

Tests for the phase-05 pipeline wiring (task 5): run_pipeline ends with FIVE
collection-level sweeps in order — staleness sync, discovery (the existing
phase-03 sweep), automatic clustering, relationship refinement, and insight
consolidation — each in its own session, each failure logged without failing
the run. No real AI: a DualFakeLLM branches on the system-prompt substring,
a constant non-zero FakeEmbedding makes every record retrieve every other at
cosine 1.0, and a fake transcription model returns a fixed non-empty transcript
so the audio path runs end-to-end."""
from __future__ import annotations

import hashlib
import json
import re
from pathlib import Path

import pytest
from sqlmodel import Session, select

import mediactl.semantic.processors as processors
from mediactl.db.models import File
from mediactl.db.session import get_session, init_db
from mediactl.semantic.models import (
    KnowledgeCluster,
    KnowledgeClusterMember,
    KnowledgeRecord,
    Relationship,
)
from mediactl.semantic.providers import Providers
from mediactl.semantic.providers.base import (
    EmbeddingModel,
    LanguageModel,
    ProviderError,
    TranscriptionModel,
)

DIM = 8


class DualFakeLLM(LanguageModel):
    """Branches on the system-prompt substring, in this priority order:

    1. "knowledge-graph assistant" -> stage-7/discovery proposals. Extracts a
       REAL candidate knowledge_id from the prompt (the first "- knowledge_id:"
       line after the "CANDIDATES:" marker) so the proposal always targets a
       retrieved candidate — order-robust, and it passes the fabrication guard.
       With no candidates it returns an empty array.
    2. "knowledge clustering assistant" -> cluster naming JSON.
    3. "relationship refinement assistant" -> a confirm decision.
    4. "knowledge consolidation assistant" -> an insight with confidence.
    5. default (stage-4 analysis) -> the standard analysis JSON.
    """

    name = "fake-llm"

    def __init__(self, analysis_response: str) -> None:
        self.analysis_response = analysis_response
        self.calls: list[tuple[str, str]] = []

    def complete(self, system: str, user: str) -> str:
        self.calls.append((system, user))
        if "knowledge-graph assistant" in system:  # stage-7 / discovery marker
            return self._stage7(user)
        if "knowledge clustering assistant" in system:  # phase-05 cluster naming
            return json.dumps({"name": "Cluster", "summary": "s"})
        if "relationship refinement assistant" in system:  # phase-05 refinement
            return json.dumps({"decision": "confirm", "reason": "r"})
        if "knowledge consolidation assistant" in system:  # phase-05 insights
            return json.dumps({"insight": "i", "confidence": 0.9})
        return self.analysis_response  # stage-4 (media analysis engine)

    def _stage7(self, user: str) -> str:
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
    retrieve no candidates — breaking clustering. A constant [1.0]*DIM gives
    cosine 1.0 between any two records, so every record retrieves every other.
    """

    name = "fake-embed"
    dimension: int = DIM

    def embed(self, texts: list[str]) -> list[list[float]]:
        return [[1.0] * DIM for _ in texts]


class FakeTranscription(TranscriptionModel):
    """Returns a FIXED non-empty transcript (the audio processor needs one)."""

    name = "fake-transcribe"

    def transcribe(self, audio_path: Path) -> str:
        return "A fixed non-empty transcript about the shared project."


class FailingTranscription(TranscriptionModel):
    """Raises ProviderError — the per-asset failure-isolation path."""

    name = "failing-transcribe"

    def transcribe(self, audio_path: Path) -> str:
        raise ProviderError("transcription backend exploded")


def _make_providers(analysis_response: str, transcription: TranscriptionModel | None = None) -> Providers:
    return Providers(
        llm=DualFakeLLM(analysis_response),
        vision=None,
        embedding=FakeEmbedding(),
        transcription=transcription if transcription is not None else FakeTranscription(),
    )


def _sha256_hex(path: Path) -> str:
    """The sha256 of a file's current bytes (what dedupe would store)."""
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


def _register_audio() -> None:
    """Register the real AudioProcessor (the autouse fixture wiped the registry)."""
    from mediactl.semantic.processors.audio import AudioProcessor

    processors.register(AudioProcessor)


ANALYSIS = json.dumps({
    "title": "Doc",
    "summary": "About the shared project.",
    "topics": ["project"],
    "entities": [{"name": "Alice", "type": "person"}],
})


def test_pipeline_processes_audio_and_runs_sweeps(db: None, tmp_path: Path) -> None:
    """Two similar text files + one mp3: all processed, and the four new sweeps
    (staleness sync, clustering, refinement, consolidation) all take effect."""
    from mediactl.semantic.pipeline import run_pipeline

    _register_text()
    _register_audio()
    a = tmp_path / "a.txt"
    b = tmp_path / "b.txt"
    a.write_text("The project kickoff notes for the shared initiative.", encoding="utf-8")
    b.write_text("The project planning notes for the shared initiative.", encoding="utf-8")
    mp3 = tmp_path / "c.mp3"
    mp3.write_bytes(b"\xff\xfb fake audio bytes")

    with get_session() as session:
        _add_file(session, str(a), sha256=_sha256_hex(a))
        _add_file(session, str(b), sha256=_sha256_hex(b))
        _add_file(session, str(mp3), sha256=_sha256_hex(mp3))

    providers = _make_providers(ANALYSIS)
    result = run_pipeline(get_session, providers)

    assert result == {"processed": 3, "skipped": 0, "failed": 0}
    with get_session() as session:
        # Audio path works end-to-end: a record exists for the mp3's sha256.
        audio_rec = session.exec(
            select(KnowledgeRecord).where(KnowledgeRecord.sha256 == _sha256_hex(mp3))
        ).first()
        assert audio_rec is not None

        # Clustering sweep: a cluster exists with the records as members, and
        # consolidation gave it an insight. Constant embeddings put all three
        # records in one component, so every record is a member of the cluster.
        clusters = session.exec(select(KnowledgeCluster)).all()
        assert len(clusters) >= 1
        cluster = clusters[0]
        members = session.exec(
            select(KnowledgeClusterMember).where(
                KnowledgeClusterMember.cluster_id == cluster.id
            )
        ).all()
        member_ids = {m.record_id for m in members}
        all_record_ids = {r.id for r in session.exec(select(KnowledgeRecord)).all()}
        assert all_record_ids <= member_ids  # every record is a cluster member
        assert cluster.insight is not None

        # Refinement sweep: at least one proposed edge was promoted to confirmed.
        rels = session.exec(select(Relationship)).all()
        assert any(r.status == "confirmed" for r in rels)


def test_pipeline_isolates_transcription_failure(db: None, tmp_path: Path) -> None:
    """A transcription ProviderError fails only the audio asset; the run continues."""
    from mediactl.semantic.pipeline import run_pipeline

    _register_text()
    _register_audio()
    a = tmp_path / "a.txt"
    a.write_text("hello world", encoding="utf-8")
    mp3 = tmp_path / "c.mp3"
    mp3.write_bytes(b"\xff\xfb fake audio bytes")

    with get_session() as session:
        _add_file(session, str(a), sha256=_sha256_hex(a))
        _add_file(session, str(mp3), sha256=_sha256_hex(mp3))

    providers = _make_providers(ANALYSIS, transcription=FailingTranscription())
    result = run_pipeline(get_session, providers)

    # The text asset still processed; the audio failure did not abort the run.
    assert result == {"processed": 1, "skipped": 0, "failed": 1}
