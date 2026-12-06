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

In-memory background job runner for the web dashboard.

Lets the browser trigger a scan or dedupe and poll its progress. Jobs run in
daemon threads so the FastAPI event loop keeps serving requests (the scan/dedupe
engines are synchronous and blocking).

State is kept in memory and mirrored to a JSON file next to the index (the
manager's `state_file`), so it survives a restart: on startup, jobs that were
still pending/running are reloaded and marked failed ("interrupted by restart"),
while completed/failed jobs keep their recorded outcome. The file is rewritten on
every state change (submit, completion, clear). Completed runs are also recorded
in the DB's `scans` table, so history survives via /api/activity.

Concurrency: SQLite allows one writer at a time (WAL). To avoid SQLITE_BUSY
contention, the manager enforces a single running job — submitting while one is
active raises JobAlreadyRunning.
"""
from __future__ import annotations

import json
import os
import threading
import uuid
from dataclasses import dataclass, field
from datetime import UTC, datetime
from pathlib import Path

log = None  # structlog logger set lazily to avoid import-order coupling


def _now() -> str:
    return datetime.now(tz=UTC).isoformat()


class JobAlreadyRunning(Exception):
    """Raised when a job is submitted while another is still running."""


@dataclass
class Job:
    """A single background operation (scan or dedupe)."""

    id: str
    kind: str  # "scan" | "dedupe"
    status: str = "pending"  # pending, running, completed, failed
    created_at: str = field(default_factory=_now)
    started_at: str | None = None
    completed_at: str | None = None

    # Progress (updated by the worker thread via report()).
    stage: str = ""
    files_processed: int = 0
    current: str | None = None

    # Outcome.
    result: dict | None = None
    error: str | None = None

    def report(self, stage: str, files_processed: int, current: str | None = None) -> None:
        """Worker-side progress update. Attribute writes are atomic under the GIL."""
        self.stage = stage
        self.files_processed = files_processed
        if current is not None:
            self.current = current

    def to_dict(self) -> dict:
        return {
            "id": self.id,
            "kind": self.kind,
            "status": self.status,
            "created_at": self.created_at,
            "started_at": self.started_at,
            "completed_at": self.completed_at,
            "stage": self.stage,
            "files_processed": self.files_processed,
            "current": self.current,
            "result": self.result,
            "error": self.error,
        }

    @classmethod
    def from_dict(cls, data: dict) -> "Job":
        """Rebuild a Job from its persisted form (inverse of to_dict).

        Tolerates missing keys so an older/partial state file still loads.
        """
        return cls(
            id=data["id"],
            kind=data.get("kind", ""),
            status=data.get("status", "pending"),
            created_at=data.get("created_at") or _now(),
            started_at=data.get("started_at"),
            completed_at=data.get("completed_at"),
            stage=data.get("stage", ""),
            files_processed=int(data.get("files_processed") or 0),
            current=data.get("current"),
            result=data.get("result"),
            error=data.get("error"),
        )


class JobManager:
    """Thread-safe registry of background jobs. One job runs at a time.

    When `state_file` is given, the registry is mirrored to that JSON file:
    loaded on construction and rewritten after every state change, so job state
    survives a process/container restart. Jobs that were still pending/running
    when the process died are reloaded as failed ("interrupted by restart");
    completed/failed jobs keep their recorded outcome.
    """

    def __init__(self, state_file: Path | str | None = None) -> None:
        self._jobs: dict[str, Job] = {}
        self._lock = threading.Lock()
        self._state_file: Path | None = Path(state_file) if state_file else None
        if self._state_file is not None:
            self._load()

    # --- Persistence --------------------------------------------------------

    def _load(self) -> None:
        """Load persisted jobs, marking any that were in-flight as interrupted.

        A job whose work was lost to a restart is marked failed (terminal) so it
        no longer blocks the one-job-at-a-time slot; its outcome is unknown, but
        it did not complete. A corrupt or partial file degrades to an empty set
        rather than crashing the app at startup.
        """
        assert self._state_file is not None
        try:
            raw = json.loads(self._state_file.read_text(encoding="utf-8"))
        except (OSError, ValueError):
            return  # no file yet, or unreadable/corrupt -> start empty

        jobs: dict[str, Job] = {}
        for item in raw if isinstance(raw, list) else []:
            try:
                job = Job.from_dict(item)
            except (KeyError, TypeError, ValueError):
                continue  # skip a malformed entry rather than drop the whole file
            if job.status in ("pending", "running"):
                job.status = "failed"
                job.error = (
                    f"{job.kind} was interrupted by a restart before it finished."
                )
                job.completed_at = _now()
            jobs[job.id] = job

        with self._lock:
            self._jobs = jobs
        # Persist the reconciled state so a subsequent restart doesn't re-mark it.
        self._persist_locked()

    def _persist_locked(self) -> None:
        """Write the current registry to disk. Caller must hold self._lock."""
        if self._state_file is None:
            return
        payload = [j.to_dict() for j in self._jobs.values()]
        tmp = self._state_file.with_name(self._state_file.name + ".tmp")
        try:
            self._state_file.parent.mkdir(parents=True, exist_ok=True)
            tmp.write_text(json.dumps(payload, indent=2), encoding="utf-8")
            os.replace(tmp, self._state_file)  # atomic on POSIX; no torn reads
        except OSError:
            if log is not None:  # best-effort; a failed write must not break jobs
                log.warning("jobs.persist_failed", path=str(self._state_file))

    # --- Job lifecycle ------------------------------------------------------

    def _any_running(self) -> bool:
        return any(j.status == "running" for j in self._jobs.values())

    def submit(self, kind: str, fn) -> Job:
        """Create and start a job.

        Args:
            kind: "scan" or "dedupe".
            fn: callable(job) that does the work, calling job.report() for
                progress and returning a result dict (or raising on failure).

        Raises:
            JobAlreadyRunning: if another job is currently running.
        """
        with self._lock:
            if self._any_running():
                raise JobAlreadyRunning("A scan or dedupe is already in progress.")
            job = Job(id=uuid.uuid4().hex, kind=kind)
            self._jobs[job.id] = job
            job.status = "running"
            job.started_at = _now()
            self._persist_locked()

        thread = threading.Thread(target=self._run, args=(job, fn), daemon=True)
        thread.start()
        return job

    def _run(self, job: Job, fn) -> None:
        try:
            result = fn(job)
            with self._lock:
                job.status = "completed"
                job.result = result if isinstance(result, dict) else {"value": result}
                self._persist_locked()
        except Exception as exc:  # noqa: BLE001 - surface any failure to the UI
            with self._lock:
                job.status = "failed"
                job.error = str(exc)
                self._persist_locked()
        finally:
            with self._lock:
                job.completed_at = _now()
                self._persist_locked()

    def get(self, job_id: str) -> Job | None:
        # Take the lock so a terminal status observed here implies the worker's
        # persist (done in the same critical section) has already flushed to disk.
        with self._lock:
            return self._jobs.get(job_id)

    def list(self, limit: int = 50) -> list[Job]:
        """Most recent first."""
        with self._lock:
            jobs = sorted(self._jobs.values(), key=lambda j: j.created_at, reverse=True)
        return jobs[:limit]

    def clear_finished(self) -> None:
        """Drop completed/failed jobs (keeps memory bounded). Persists the trim."""
        with self._lock:
            keep = [j for j in self._jobs.values() if j.status == "running"]
            self._jobs = {j.id: j for j in keep}
            self._persist_locked()


# Default manager shared by the app. Tests inject their own via create_app().
_default_manager = JobManager()


def get_default_manager() -> JobManager:
    return _default_manager
