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

Tests for the web dashboard's background job runner (mediactl/jobs.py) and its
FastAPI endpoints in mediactl/webapp.py: token auth (fail-closed), the one-job-
at-a-time guard, and a real local scan that reports progress to the poller.
"""
from __future__ import annotations

import json
import time
from pathlib import Path

import pytest
from fastapi.testclient import TestClient

from mediactl.config import Config, DatabaseConfig, LocalConfig
from mediactl.jobs import JobAlreadyRunning, JobManager
from mediactl.webapp import create_app

TOKEN = "test-secret-token"


def _local_config(tmp_path: Path) -> Config:
    """A config that scans a local dir and writes the DB inside tmp_path."""
    media = tmp_path / "media"
    media.mkdir()
    (media / "a.txt").write_bytes(b"hello world")
    (media / "b.bin").write_bytes(bytes(range(256)))
    return Config(
        local=LocalConfig(path=str(media)),
        database=DatabaseConfig(path=str(tmp_path / "mediahub.db")),
    )


def _client_with_cfg(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> TestClient:
    cfg = _local_config(tmp_path)
    monkeypatch.setenv("MEDIAHUB_API_TOKEN", TOKEN)
    return TestClient(create_app(cfg.db_path, cfg=cfg))


def _auth() -> dict:
    return {"Authorization": f"Bearer {TOKEN}"}


# --- Token auth (fail-closed) ---------------------------------------------

def test_jobs_disabled_without_token(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    """No MEDIAHUB_API_TOKEN set -> mutating endpoints are disabled (503)."""
    cfg = _local_config(tmp_path)
    monkeypatch.delenv("MEDIAHUB_API_TOKEN", raising=False)
    c = TestClient(create_app(cfg.db_path, cfg=cfg))
    r = c.post("/api/jobs", json={"kind": "scan"})
    assert r.status_code == 503


def test_jobs_reject_bad_token(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    cfg = _local_config(tmp_path)
    monkeypatch.setenv("MEDIAHUB_API_TOKEN", TOKEN)
    c = TestClient(create_app(cfg.db_path, cfg=cfg))
    r = c.post("/api/jobs", json={"kind": "scan"}, headers={"Authorization": "Bearer wrong"})
    assert r.status_code == 401


def test_jobs_reject_missing_token(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    c = _client_with_cfg(tmp_path, monkeypatch)
    r = c.post("/api/jobs", json={"kind": "scan"})  # no Authorization header
    assert r.status_code == 401


def test_jobs_reject_unknown_kind(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    c = _client_with_cfg(tmp_path, monkeypatch)
    r = c.post("/api/jobs", json={"kind": "backup"}, headers=_auth())
    assert r.status_code == 400


# --- Job lifecycle: a real local scan -------------------------------------

def _poll_until_done(c: TestClient, job_id: str, timeout: float = 10.0) -> dict:
    """Poll GET /api/jobs/{id} until the job leaves 'running' (or timeout)."""
    deadline = time.monotonic() + timeout
    while True:
        body = c.get(f"/api/jobs/{job_id}").json()
        if body["status"] in ("completed", "failed"):
            return body
        assert time.monotonic() < deadline, f"job did not finish: {body}"
        time.sleep(0.05)


def test_scan_job_runs_and_reports_progress(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    c = _client_with_cfg(tmp_path, monkeypatch)

    r = c.post("/api/jobs", json={"kind": "scan"}, headers=_auth())
    assert r.status_code == 200, r.text
    job_id = r.json()["id"]
    assert r.json()["kind"] == "scan"

    body = _poll_until_done(c, job_id)
    assert body["status"] == "completed", body
    # The scan walked the two seeded files.
    assert body["result"]["files_scanned"] == 2
    # Progress was reported (stage name + a file count that reached the total).
    assert body["files_processed"] >= 2


def test_scan_job_creates_activity_row(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    """A completed scan is recorded in the index, so it shows in /api/activity."""
    c = _client_with_cfg(tmp_path, monkeypatch)
    job_id = c.post("/api/jobs", json={"kind": "scan"}, headers=_auth()).json()["id"]
    _poll_until_done(c, job_id)

    items = c.get("/api/activity").json()["items"]
    assert len(items) == 1
    assert items[0]["files_scanned"] == 2


def test_get_job_unknown_id(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    c = _client_with_cfg(tmp_path, monkeypatch)
    assert c.get("/api/jobs/does-not-exist").status_code == 404


def test_list_jobs_includes_recent(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    c = _client_with_cfg(tmp_path, monkeypatch)
    job_id = c.post("/api/jobs", json={"kind": "scan"}, headers=_auth()).json()["id"]
    _poll_until_done(c, job_id)

    items = c.get("/api/jobs").json()["items"]
    assert any(j["id"] == job_id for j in items)


# --- One-job-at-a-time guard ----------------------------------------------

def test_second_job_rejected_while_one_running(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    """Submitting while a job is active returns 409 (SQLite single-writer)."""
    cfg = _local_config(tmp_path)
    monkeypatch.setenv("MEDIAHUB_API_TOKEN", TOKEN)
    manager = JobManager()

    # Seed a job that blocks, so it is still 'running' when we POST.
    def blocker(job) -> dict:
        time.sleep(0.5)
        return {"ok": True}

    manager.submit("scan", blocker)
    c = TestClient(create_app(cfg.db_path, cfg=cfg, manager=manager))

    r = c.post("/api/jobs", json={"kind": "dedupe"}, headers=_auth())
    assert r.status_code == 409


def test_job_manager_raises_when_busy() -> None:
    manager = JobManager()

    def blocker(job) -> dict:
        time.sleep(0.3)
        return {}

    manager.submit("scan", blocker)
    with pytest.raises(JobAlreadyRunning):
        manager.submit("dedupe", lambda j: {})


# --- Persistence across restarts ------------------------------------------

def _write_state(path, jobs) -> None:
    path.write_text(json.dumps(jobs), encoding="utf-8")


def test_reload_preserves_completed_job(tmp_path: Path) -> None:
    """A completed job loaded from disk keeps its status and result."""
    state = tmp_path / "jobs.json"
    _write_state(
        state,
        [
            {
                "id": "abc123",
                "kind": "scan",
                "status": "completed",
                "created_at": "2026-01-01T00:00:00+00:00",
                "started_at": "2026-01-01T00:00:01+00:00",
                "completed_at": "2026-01-01T00:00:05+00:00",
                "stage": "scanning",
                "files_processed": 42,
                "current": None,
                "result": {"files_scanned": 42},
                "error": None,
            }
        ],
    )

    manager = JobManager(state_file=state)
    job = manager.get("abc123")
    assert job is not None
    assert job.status == "completed"
    assert job.result == {"files_scanned": 42}


def test_reload_marks_running_job_interrupted(tmp_path: Path) -> None:
    """A job that was still running when the process died is reloaded as failed,
    and no longer blocks the one-job-at-a-time slot."""
    state = tmp_path / "jobs.json"
    _write_state(
        state,
        [
            {
                "id": "running1",
                "kind": "dedupe",
                "status": "running",
                "created_at": "2026-01-01T00:00:00+00:00",
                "started_at": "2026-01-01T00:00:01+00:00",
                "completed_at": None,
                "stage": "hashing",
                "files_processed": 7,
                "current": None,
                "result": None,
                "error": None,
            }
        ],
    )

    manager = JobManager(state_file=state)
    job = manager.get("running1")
    assert job is not None
    assert job.status == "failed"
    assert job.error and "interrupted by a restart" in job.error

    # The interrupted job must not hold the slot: a new submit is allowed (it
    # would raise JobAlreadyRunning otherwise). We don't assert its status — the
    # worker may finish before we look; only that submit succeeded matters here.
    fresh = manager.submit("scan", lambda j: {"ok": True})
    assert fresh.id and fresh.kind == "scan"


def test_reload_corrupt_file_degrades_to_empty(tmp_path: Path) -> None:
    """A corrupt state file must not crash startup — it degrades to no jobs."""
    state = tmp_path / "jobs.json"
    state.write_text("{this is not valid json", encoding="utf-8")

    manager = JobManager(state_file=state)
    assert manager.list() == []


def test_persist_roundtrip(tmp_path: Path) -> None:
    """A completed job is written to disk and reloaded by a fresh manager."""
    state = tmp_path / "jobs.json"
    m1 = JobManager(state_file=state)

    job_id = m1.submit("scan", lambda j: {"files_scanned": 3}).id
    _wait_done(m1, job_id)

    # The file now holds the completed job.
    assert state.exists()
    m2 = JobManager(state_file=state)
    reloaded = m2.get(job_id)
    assert reloaded is not None
    assert reloaded.status == "completed"
    assert reloaded.result == {"files_scanned": 3}


def _wait_done(manager: JobManager, job_id: str, timeout: float = 5.0) -> None:
    deadline = time.monotonic() + timeout
    while True:
        job = manager.get(job_id)
        assert job is not None
        if job.status in ("completed", "failed"):
            return
        assert time.monotonic() < deadline, f"job did not finish: {job.to_dict()}"
        time.sleep(0.02)


def test_webapp_jobs_survive_restart(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    """App-level: a completed job persists to jobs.json next to the index and is
    still listed after the app (and its in-memory manager) is rebuilt."""
    cfg = _local_config(tmp_path)
    monkeypatch.setenv("MEDIAHUB_API_TOKEN", TOKEN)

    c1 = TestClient(create_app(cfg.db_path, cfg=cfg))
    job_id = c1.post("/api/jobs", json={"kind": "scan"}, headers=_auth()).json()["id"]
    _poll_until_done(c1, job_id)

    # The state file lives next to the index (on the same volume).
    state = cfg.db_path.with_name("jobs.json")
    assert state.exists()

    # Rebuild the app -> a fresh manager that must reload from disk.
    c2 = TestClient(create_app(cfg.db_path, cfg=cfg))
    items = c2.get("/api/jobs").json()["items"]
    assert any(j["id"] == job_id and j["status"] == "completed" for j in items)
