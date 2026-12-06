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

Tests for the DB-backed semantic job layer (mediactl/semantic/jobs.py):
job/run lifecycle, per-asset locking, restart reconciliation, and the
incremental eligible-files query.

Note: sessions are short-lived (one per block) to mirror how the pipeline uses
them and to prove cross-connection durability. Scalar values (ids, statuses) are
captured *inside* the session block because ORM attributes expire on commit and
cannot be read from a detached instance.
"""
from __future__ import annotations

from pathlib import Path

import pytest
from sqlmodel import Session, select

from mediactl.db.models import File
from mediactl.db.session import get_session, init_db
from mediactl.semantic.jobs import (
    SemanticJobAlreadyRunning,
    claim_asset,
    create_job,
    eligible_files,
    finish_run,
    reconcile_after_restart,
    release_asset,
    start_run,
)
from mediactl.semantic.models import (
    KnowledgeRecord,
    SemanticAssetState,
    SemanticJob,
    SemanticJobRun,
)


def _make_file(
    path: str,
    sha256: str | None = "a" * 64,
    md5: str | None = "b" * 32,
) -> File:
    return File(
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


def _add_file(session: Session, path: str, **kwargs) -> int:
    """Insert a File row and return its id (captured before the session closes)."""
    f = _make_file(path, **kwargs)
    session.add(f)
    session.commit()
    session.refresh(f)
    return f.id


def _asset_status(session: Session, file_id: int) -> str:
    state = session.exec(
        select(SemanticAssetState).where(SemanticAssetState.file_id == file_id)
    ).one()
    return state.status


def _add_record(session: Session, sha256: str) -> int:
    """Insert a KnowledgeRecord (so release_asset's record_id FK holds) and return its id."""
    rec = KnowledgeRecord(
        knowledge_id="kn_" + sha256[:16],
        sha256=sha256,
        status="active",
        processed_at="2020-01-01T00:00:00+00:00",
    )
    session.add(rec)
    session.commit()
    session.refresh(rec)
    return rec.id


@pytest.fixture
def db(tmp_path: Path):
    """Fresh temp DB per test."""
    init_db(tmp_path / "test.db")


def test_job_run_lifecycle(db: None) -> None:
    """create -> start -> finish(completed); statuses correct."""
    with get_session() as session:
        job = create_job(session, "nightly", filters={"extensions": ["txt"]})
        assert job.status == "active"
        assert job.name == "nightly"

        run = start_run(session, job)
        assert run.status == "running"
        assert run.started_at is not None

        finish_run(session, run, status="completed")
        assert run.status == "completed"
        assert run.completed_at is not None


def test_second_start_while_running_raises(db: None) -> None:
    """Starting a second run while one is running raises SemanticJobAlreadyRunning."""
    with get_session() as session:
        job = create_job(session, "nightly")
        start_run(session, job)

    with pytest.raises(SemanticJobAlreadyRunning), get_session() as session:
        job = session.exec(select(SemanticJob).where(SemanticJob.name == "nightly")).one()
        start_run(session, job)


def test_claim_asset_lock_is_exclusive(db: None) -> None:
    """claim(file) True; second claim same file False."""
    with get_session() as session:
        fid = _add_file(session, "/media/a.txt")

    with get_session() as session:
        assert claim_asset(session, fid) is True

    with get_session() as session:
        assert claim_asset(session, fid) is False


def test_release_asset_terminal_states(db: None) -> None:
    """done/failed/skipped all accepted from processing."""
    for status in ("done", "failed", "skipped"):
        with get_session() as session:
            fid = _add_file(session, f"/media/{status}.txt")

        with get_session() as session:
            assert claim_asset(session, fid) is True

        record_id = None
        if status == "done":
            with get_session() as session:
                record_id = _add_record(session, "a" * 64)

        with get_session() as session:
            release_asset(session, fid, status=status, record_id=record_id)

        with get_session() as session:
            assert _asset_status(session, fid) == status


def test_restart_reconciles_inflight_assets(db: None) -> None:
    """REVIEW FOCUS #4: claim 2 assets, new session + reconcile_after_restart ->
    both 'interrupted', run 'interrupted'; done asset untouched."""
    with get_session() as session:
        f1 = _add_file(session, "/media/a.txt")
        f2 = _add_file(session, "/media/b.txt")
        f3 = _add_file(session, "/media/c.txt")

    with get_session() as session:
        create_job(session, "nightly")
        job = session.exec(select(SemanticJob).where(SemanticJob.name == "nightly")).one()
        start_run(session, job)

    # Claim two assets (in-flight), complete the third.
    with get_session() as session:
        assert claim_asset(session, f1) is True
    with get_session() as session:
        assert claim_asset(session, f2) is True
    with get_session() as session:
        assert claim_asset(session, f3) is True
    with get_session() as session:
        rec_id = _add_record(session, "a" * 64)
    with get_session() as session:
        release_asset(session, f3, status="done", record_id=rec_id)

    # Simulate restart: fresh session, reconcile.
    with get_session() as session:
        reconciled = reconcile_after_restart(session)

    assert reconciled == 2

    with get_session() as session:
        s1 = _asset_status(session, f1)
        s2 = _asset_status(session, f2)
        s3 = _asset_status(session, f3)
        run = session.exec(select(SemanticJobRun)).one()
        run_status = run.status

    assert s1 == "interrupted"
    assert s2 == "interrupted"
    # Done asset untouched.
    assert s3 == "done"
    # Run flipped to interrupted (terminal).
    assert run_status == "interrupted"


def test_eligible_files_skips_done_matching_hash(db: None) -> None:
    """done + last_hash == sha256 -> excluded."""
    with get_session() as session:
        fid = _add_file(session, "/media/a.txt", sha256="a" * 64)
        rec_id = _add_record(session, "a" * 64)
    with get_session() as session:
        release_asset(session, fid, status="done", record_id=rec_id)

    with get_session() as session:
        # Set last_hash to match the file's sha256 (release_asset does not set it;
        # the pipeline sets it on done — emulate that here).
        state = session.exec(
            select(SemanticAssetState).where(SemanticAssetState.file_id == fid)
        ).one()
        state.last_hash = "a" * 64
        session.add(state)
        session.commit()

    with get_session() as session:
        result = eligible_files(session, None)
    assert all(x.id != fid for x in result)


def test_eligible_files_includes_changed_hash(db: None) -> None:
    """done + last_hash != sha256 -> included."""
    with get_session() as session:
        fid = _add_file(session, "/media/a.txt", sha256="a" * 64)
        rec_id = _add_record(session, "a" * 64)
    with get_session() as session:
        release_asset(session, fid, status="done", record_id=rec_id)

    with get_session() as session:
        state = session.exec(
            select(SemanticAssetState).where(SemanticAssetState.file_id == fid)
        ).one()
        state.last_hash = "c" * 64  # different from file.sha256
        session.add(state)
        session.commit()

    with get_session() as session:
        result = eligible_files(session, None)
    assert any(x.id == fid for x in result)


def test_eligible_files_respects_filters(db: None) -> None:
    """extension + directory filters narrow results."""
    with get_session() as session:
        f_txt = _add_file(session, "/media/docs/a.txt")
        f_jpg = _add_file(session, "/media/photos/b.jpg")

    with get_session() as session:
        # Extension filter only.
        result = eligible_files(session, {"extensions": ["txt"]})
    assert [x.id for x in result] == [f_txt]

    with get_session() as session:
        # Directory filter only.
        result = eligible_files(session, {"directories": ["/media/photos"]})
    assert [x.id for x in result] == [f_jpg]

    with get_session() as session:
        # Both filters.
        result = eligible_files(
            session, {"extensions": ["txt"], "directories": ["/media/docs"]}
        )
    assert [x.id for x in result] == [f_txt]
