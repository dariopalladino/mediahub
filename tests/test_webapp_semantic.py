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

Tests for the phase-04 web knowledge + semantic-job scheduling endpoints
(mediactl/webapp.py): read-only knowledge browsing, job creation (token- and
cfg-gated), and run triggering with the no-concurrent-run 409 guarantee.

Seeding mirrors tests/test_semantic_query.py; fixtures mirror
tests/test_webapp.py (_cfg_for, the MEDIAHUB_API_TOKEN pattern).
"""
from __future__ import annotations

import json
from pathlib import Path

import pytest
from fastapi.testclient import TestClient

from mediactl.config import Config, DatabaseConfig, LocalConfig, SemanticConfig
from mediactl.db.models import File
from mediactl.db.session import get_session, init_db
from mediactl.semantic.models import KnowledgeFile, KnowledgeRecord, Relationship
from mediactl.webapp import create_app

DIM = 8


def _cfg_for(db_path: Path) -> Config:
    """A minimal config bound to the temp index, with semantic enabled."""
    return Config(
        database=DatabaseConfig(path=str(db_path)),
        local=LocalConfig(path="/media"),
        semantic=SemanticConfig(enabled=True, embedding_dimension=DIM),
    )


def _seed_knowledge(db_path: Path) -> dict[str, str]:
    """Two files with two knowledge records (A and B), linked via KnowledgeFile,
    plus one A->B relationship. Returns {label: knowledge_id}."""
    init_db(db_path, embedding_dimension=DIM)
    with get_session() as s:
        fa = File(
            path="/media/a.jpg", filename="a.jpg", extension="jpg", size_bytes=10,
            path_type="local", sha256="a" * 64, scan_status="indexed",
            first_seen_at="2026-01-01T00:00:00Z", last_seen_at="2026-01-01T00:00:00Z",
            indexed_at="2026-01-01T00:00:00Z",
        )
        fb = File(
            path="/media/b.jpg", filename="b.jpg", extension="jpg", size_bytes=10,
            path_type="local", sha256="b" * 64, scan_status="indexed",
            first_seen_at="2026-01-02T00:00:00Z", last_seen_at="2026-01-02T00:00:00Z",
            indexed_at="2026-01-02T00:00:00Z",
        )
        s.add(fa)
        s.add(fb)
        s.flush()
        ra = KnowledgeRecord(
            knowledge_id="kn_aaa", sha256="a" * 64, title="Record A",
            summary="About Alice.", topics=json.dumps(["project"]),
            status="done", processed_at="2026-01-01T00:00:00Z",
        )
        rb = KnowledgeRecord(
            knowledge_id="kn_bbb", sha256="b" * 64, title="Record B",
            summary="More about Alice.", topics=json.dumps(["project"]),
            status="done", processed_at="2026-01-02T00:00:00Z",
        )
        s.add(ra)
        s.add(rb)
        s.flush()
        s.add(KnowledgeFile(file_id=fa.id, record_id=ra.id))  # type: ignore[arg-type]
        s.add(KnowledgeFile(file_id=fb.id, record_id=rb.id))  # type: ignore[arg-type]
        s.add(
            Relationship(
                source_record_id=ra.id, target_record_id=rb.id,  # type: ignore[arg-type]
                type="same_entity", justification="both about Alice",
                confidence=0.9, status="confirmed",
                created_at="2026-01-03T00:00:00Z",
            )
        )
        s.commit()
    return {"a": "kn_aaa", "b": "kn_bbb"}


@pytest.fixture
def client_with_records(tmp_path: Path) -> TestClient:
    db = tmp_path / "mediahub.db"
    _seed_knowledge(db)
    return TestClient(create_app(db, cfg=_cfg_for(db)))


# --- Read-only knowledge endpoints ------------------------------------------

def test_knowledge_list_and_stats(client_with_records: TestClient) -> None:
    r = client_with_records.get("/api/knowledge")
    assert r.status_code == 200
    items = r.json()["items"]
    assert len(items) == 2
    assert {it["knowledge_id"] for it in items} == {"kn_aaa", "kn_bbb"}
    # Newest first (processed_at desc).
    assert items[0]["knowledge_id"] == "kn_bbb"

    s = client_with_records.get("/api/knowledge/stats")
    assert s.status_code == 200
    body = s.json()
    assert body["records"] == 2
    assert body["active_records"] == 2


def test_knowledge_detail_and_404(client_with_records: TestClient) -> None:
    r = client_with_records.get("/api/knowledge/kn_aaa")
    assert r.status_code == 200
    body = r.json()
    assert body["knowledge_id"] == "kn_aaa"
    assert body["title"] == "Record A"
    assert body["files"] == [{"id": 1, "path": "/media/a.jpg", "extension": "jpg"}]

    assert client_with_records.get("/api/knowledge/nope").status_code == 404


def test_knowledge_related(client_with_records: TestClient) -> None:
    r = client_with_records.get("/api/knowledge/kn_aaa/related")
    assert r.status_code == 200
    items = r.json()["items"]
    # A's related includes B (the edge is stored A->B).
    assert any(it["knowledge_id"] == "kn_bbb" for it in items)


# --- Mutating endpoints: token + cfg gating (fail-closed) --------------------

def test_create_semantic_job_disabled_without_token(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Fail-closed (Review Focus #4): no MEDIAHUB_API_TOKEN -> 503 even with cfg."""
    monkeypatch.delenv("MEDIAHUB_API_TOKEN", raising=False)
    db = tmp_path / "mediahub.db"
    _seed_knowledge(db)
    c = TestClient(create_app(db, cfg=_cfg_for(db)))
    r = c.post("/api/semantic-jobs", json={"name": "nightly"})
    assert r.status_code == 503


def test_create_semantic_job_wrong_token(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setenv("MEDIAHUB_API_TOKEN", "right-token")
    db = tmp_path / "mediahub.db"
    _seed_knowledge(db)
    c = TestClient(create_app(db, cfg=_cfg_for(db)))
    r = c.post(
        "/api/semantic-jobs", json={"name": "nightly"},
        headers={"Authorization": "Bearer wrong"},
    )
    assert r.status_code == 401


def test_create_semantic_job_ok(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("MEDIAHUB_API_TOKEN", "right-token")
    db = tmp_path / "mediahub.db"
    _seed_knowledge(db)
    c = TestClient(create_app(db, cfg=_cfg_for(db)))
    headers = {"Authorization": "Bearer right-token"}

    r = c.post("/api/semantic-jobs", json={"name": "nightly"}, headers=headers)
    assert r.status_code == 200
    body = r.json()
    assert isinstance(body["id"], int)
    assert body["name"] == "nightly"
    assert body["status"] == "active"


# --- Mutating endpoints: run triggering (no concurrent second run) -----------

def test_run_semantic_job_conflict_409(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Review Focus #3: a second POST /run while a non-terminal run exists -> 409."""
    import mediactl.webapp as webapp

    # No-op worker: the run stays 'running' so it blocks a second start.
    monkeypatch.setattr(webapp, "_semantic_run_worker", lambda job_id, run_id: None)
    monkeypatch.setenv("MEDIAHUB_API_TOKEN", "right-token")
    db = tmp_path / "mediahub.db"
    _seed_knowledge(db)
    c = TestClient(create_app(db, cfg=_cfg_for(db)))
    headers = {"Authorization": "Bearer right-token"}

    job_id = c.post("/api/semantic-jobs", json={"name": "nightly"}, headers=headers).json()["id"]

    r1 = c.post(f"/api/semantic-jobs/{job_id}/run", headers=headers)
    assert r1.status_code == 200
    body = r1.json()
    assert isinstance(body["run_id"], int)
    assert body["status"] == "running"

    # A non-terminal run exists -> the second start is refused.
    r2 = c.post(f"/api/semantic-jobs/{job_id}/run", headers=headers)
    assert r2.status_code == 409

    # Exactly one run row was created, and it is still running (no-op worker).
    runs = c.get(f"/api/semantic-jobs/{job_id}/runs").json()["items"]
    assert len(runs) == 1
    assert runs[0]["status"] == "running"


def test_run_semantic_job_unknown_404(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    import mediactl.webapp as webapp

    monkeypatch.setattr(webapp, "_semantic_run_worker", lambda job_id, run_id: None)
    monkeypatch.setenv("MEDIAHUB_API_TOKEN", "right-token")
    db = tmp_path / "mediahub.db"
    _seed_knowledge(db)
    c = TestClient(create_app(db, cfg=_cfg_for(db)))
    headers = {"Authorization": "Bearer right-token"}

    r = c.post("/api/semantic-jobs/999/run", headers=headers)
    assert r.status_code == 404
