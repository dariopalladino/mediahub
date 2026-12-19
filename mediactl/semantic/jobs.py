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

DB-backed semantic job layer: persistent jobs/runs plus per-asset locking and
restart reconciliation.

This is the concurrency + durability backbone for the semantic pipeline (Task 6).
Jobs and runs persist in SQLite so they survive restarts; a per-asset lock
prevents two workers from processing the same file concurrently. On startup, any
asset left in 'processing' and any run left in 'running'/'pending' are reconciled
to 'interrupted' so nothing is stuck (Review Focus #4).

All writes go through the caller's session (WAL, single writer). Every mutating
function commits so state is durable and visible to other connections — that is
what makes the per-asset lock effective across workers: an uncommitted claim would
be invisible to a second worker's connection.

Timestamps follow mediactl/jobs.py::_now() (UTC ISO-8601).
"""
from __future__ import annotations

import json
from datetime import UTC, datetime

from sqlalchemy import and_, func, or_, select, text, update
from sqlmodel import Session

from mediactl.db.models import File
from mediactl.semantic.models import SemanticAssetState, SemanticJob, SemanticJobRun

# Run lifecycle. Non-terminal runs block a new start_run for the same job;
# terminal runs are final outcomes.
NON_TERMINAL_RUN_STATUSES = ("pending", "running")
TERMINAL_RUN_STATUSES = ("completed", "failed", "cancelled", "interrupted")

# The asset state that means a file is currently locked by a worker.
_PROCESSING = "processing"


def _now() -> str:
    """UTC ISO-8601 timestamp (same convention as mediactl/jobs.py::_now)."""
    return datetime.now(tz=UTC).isoformat()


class SemanticJobAlreadyRunning(Exception):
    """Raised when start_run is called while the job has a non-terminal run."""


def create_job(
    session: Session,
    name: str,
    filters: dict | None = None,
    trigger: str = "manual",
    cron_expr: str | None = None,
    provider: str = "ollama",
    model_name: str = "",
    batch_size: int = 10,
) -> SemanticJob:
    """Create a named semantic job (status 'active').

    ``filters`` is JSON-encoded into filters_json; pass None for no filter.
    """
    job = SemanticJob(
        name=name,
        filters_json=json.dumps(filters) if filters is not None else None,
        trigger=trigger,
        cron_expr=cron_expr,
        provider=provider,
        model_name=model_name,
        batch_size=batch_size,
        status="active",
        created_at=_now(),
    )
    session.add(job)
    session.commit()
    session.refresh(job)
    return job


def start_run(session: Session, job: SemanticJob) -> SemanticJobRun:
    """Start a run for ``job`` (status 'running', started_at stamped).

    Raises SemanticJobAlreadyRunning if the job already has a non-terminal run
    (pending or running), so a job cannot be started twice concurrently.
    """
    existing = session.execute(
        select(SemanticJobRun).where(
            SemanticJobRun.job_id == job.id,
            SemanticJobRun.status.in_(NON_TERMINAL_RUN_STATUSES),
        )
    ).scalars().first()
    if existing is not None:
        raise SemanticJobAlreadyRunning(
            f"Job '{job.name}' already has a run in progress (run {existing.id})."
        )

    run = SemanticJobRun(job_id=job.id, status="running", started_at=_now())
    session.add(run)
    session.commit()
    session.refresh(run)
    return run


def finish_run(
    session: Session, run: SemanticJobRun, status: str, error: str | None = None
) -> None:
    """Move ``run`` to a terminal status, stamping completed_at.

    Raises ValueError if ``status`` is not one of TERMINAL_RUN_STATUSES.
    """
    if status not in TERMINAL_RUN_STATUSES:
        raise ValueError(
            f"finish_run requires a terminal status, got {status!r}; "
            f"expected one of {TERMINAL_RUN_STATUSES}."
        )
    run.status = status
    run.completed_at = _now()
    if error is not None:
        run.error = error
    session.add(run)
    session.commit()


def claim_asset(session: Session, file_id: int) -> bool:
    """Atomically acquire the per-asset lock for ``file_id``.

    Inserts a 'processing' row, or — if one already exists — flips it to
    'processing' only when its current status is not already 'processing'. The
    whole thing is a single INSERT ... ON CONFLICT statement, so two workers can
    never both win: the loser's UPDATE matches no row and reports 0 changes.

    Returns True if this call acquired the lock, False if the asset was already
    being processed.
    """
    now = _now()
    result = session.execute(
        text(
            "INSERT INTO semantic_asset_state (file_id, status, updated_at) "
            "VALUES (:file_id, 'processing', :now) "
            "ON CONFLICT (file_id) DO UPDATE SET status = 'processing', updated_at = :now2 "
            "WHERE semantic_asset_state.status != 'processing'"
        ),
        {"file_id": file_id, "now": now, "now2": now},
    )
    session.commit()
    return result.rowcount > 0


def release_asset(
    session: Session,
    file_id: int,
    status: str,
    record_id: int | None = None,
    error: str | None = None,
) -> None:
    """Terminal transition out of 'processing' for ``file_id``.

    Sets the asset's final status (done/failed/skipped), optionally recording the
    knowledge record id and an error. The row is created if absent so a release
    without a prior claim still lands durably.
    """
    now = _now()
    state = session.execute(
        select(SemanticAssetState).where(SemanticAssetState.file_id == file_id)
    ).scalars().first()
    if state is None:
        state = SemanticAssetState(file_id=file_id, status=status, updated_at=now)
        session.add(state)
    else:
        state.status = status
        state.updated_at = now
    if record_id is not None:
        state.record_id = record_id
    if error is not None:
        state.error = error
    session.commit()


def reconcile_after_restart(session: Session) -> int:
    """Reconcile state after a restart.

    Any asset left in 'processing' is flipped to 'interrupted' (kept re-eligible
    for the next run); any run left in 'running'/'pending' is flipped to
    'interrupted'. Done assets are untouched. Returns the number of assets
    reconciled. Called at app startup (wired in Task 7).
    """
    now = _now()
    asset_result = session.execute(
        update(SemanticAssetState)
        .where(SemanticAssetState.status == _PROCESSING)
        .values(status="interrupted", updated_at=now)
    )
    session.execute(
        update(SemanticJobRun)
        .where(SemanticJobRun.status.in_(NON_TERMINAL_RUN_STATUSES))
        .values(status="interrupted", completed_at=now)
    )
    session.commit()
    return asset_result.rowcount


def eligible_files(session: Session, filters: dict | None) -> list[File]:
    """Files eligible for semantic processing.

    Returns files from the index, excluding those already 'done' with a matching
    hash (unchanged content — reprocessing would be wasted work). A file's
    effective hash is ``sha256`` with an ``md5`` fallback; a 'done' file is
    excluded only when its recorded last_hash equals that effective hash. A file
    with no hash at all is always re-eligible (we cannot know it is unchanged).

    Applies the optional ``filters`` dict:
      - ``extensions``: keep files whose extension is in the list.
      - ``directories``: keep files whose path is under any listed directory.
      - ``categories``: keep files whose mime_type starts with "<category>/" —
        the index has no dedicated category column, so mime_type (the stored
        media type) is what a category filter matches against.
    """
    effective_hash = func.coalesce(File.sha256, File.md5)
    stmt = (
        select(File)
        .outerjoin(
            SemanticAssetState,
            and_(
                SemanticAssetState.file_id == File.id,
                SemanticAssetState.status == "done",
            ),
        )
        .where(
            or_(
                # No 'done' asset-state row -> never completed, so eligible.
                SemanticAssetState.file_id.is_(None),
                # Done but no hash recorded -> cannot confirm unchanged, re-eligible.
                SemanticAssetState.last_hash.is_(None),
                # File has no hash at all -> cannot confirm unchanged, re-eligible.
                effective_hash.is_(None),
                # Done with a hash that differs from the file's current hash.
                SemanticAssetState.last_hash != effective_hash,
            )
        )
    )

    if filters:
        extensions = filters.get("extensions")
        if extensions:
            stmt = stmt.where(File.extension.in_(list(extensions)))

        directories = filters.get("directories")
        if directories:
            dir_clauses = [File.path.like(f"{d.rstrip('/')}/%") for d in directories]
            stmt = stmt.where(or_(*dir_clauses))

        categories = filters.get("categories")
        if categories:
            cat_clauses = [File.mime_type.like(f"{c}/%") for c in categories]
            stmt = stmt.where(or_(*cat_clauses))

    return session.execute(stmt).scalars().all()
