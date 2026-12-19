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

Tests for the `knowledge` CLI sub-app (mediactl/cli.py) and the webapp
startup reconcile: `knowledge run` / `status` / `list` driven through
typer.testing.CliRunner with fake providers injected via the pipeline's
module-level test seam, plus a lifespan test that an interrupted run is
reconciled on webapp startup.

No real AI: a fake processor for 'txt' plus fake LLM/embedding providers,
mirroring tests/test_semantic_pipeline.py.
"""
from __future__ import annotations

import hashlib
import json
from pathlib import Path

import pytest
from sqlmodel import Session, select
from typer.testing import CliRunner

import mediactl.semantic.pipeline as pipeline_mod
import mediactl.semantic.processors as processors
from mediactl.cli import app
from mediactl.db.models import File
from mediactl.db.session import get_session, init_db
from mediactl.semantic.jobs import create_job, start_run
from mediactl.semantic.models import (
    KnowledgeFile,
    KnowledgeRecord,
    SemanticAssetState,
    SemanticJob,
    SemanticJobRun,
)
from mediactl.semantic.processors import register
from mediactl.semantic.processors.base import SemanticProcessor
from mediactl.semantic.providers import Providers
from mediactl.semantic.providers.base import EmbeddingModel, LanguageModel

DIM = 8


class FakeLLM(LanguageModel):
    """LanguageModel fake returning a fixed response; counts calls."""

    name = "fake-llm"

    def __init__(self, response: str) -> None:
        self.response = response
        self.calls: list[tuple[str, str]] = []

    def complete(self, system: str, user: str) -> str:
        self.calls.append((system, user))
        return self.response


class FakeEmbedding(EmbeddingModel):
    """EmbeddingModel fake returning a fixed-length vector per text."""

    name = "fake-embed"
    dimension: int = DIM

    def __init__(self, length: int | None = None) -> None:
        self.length = length if length is not None else DIM

    def embed(self, texts: list[str]) -> list[list[float]]:
        return [[float(i % 3) / DIM] * self.length for i, _ in enumerate(texts)]


class FakeTextProcessor(SemanticProcessor):
    """Test processor for 'txt': reads the file, fixed valid analysis."""

    version = "test-1"
    extensions = ("txt",)

    def supports(self, extension: str) -> bool:
        return extension == "txt"

    def extract_content(self, file_path: Path) -> str:
        return file_path.read_text(encoding="utf-8")

    def analyse(self, content: str, llm: LanguageModel):
        # Use the base implementation (prompt + parse) so behaviour is exactly
        # what the pipeline sees in production.
        return super().analyse(content, llm)


class FakeMdProcessor(SemanticProcessor):
    """Test processor for 'md': reads the file, fixed valid analysis."""

    version = "test-1"
    extensions = ("md",)

    def supports(self, extension: str) -> bool:
        return extension == "md"

    def extract_content(self, file_path: Path) -> str:
        return file_path.read_text(encoding="utf-8")

    def analyse(self, content: str, llm: LanguageModel):
        return super().analyse(content, llm)


VALID_RESPONSE = json.dumps(
    {
        "title": "Test Title",
        "description": "A test document.",
        "summary": "Summary of the test document.",
        "topics": ["testing"],
        "entities": [{"name": "Alice", "type": "person"}],
        "dates": ["2026-01-01"],
        "locations": [],
    }
)


def _make_providers() -> Providers:
    return Providers(
        llm=FakeLLM(VALID_RESPONSE),
        vision=None,
        embedding=FakeEmbedding(),
        transcription=None,
    )


def _sha256_hex(path: Path) -> str:
    return hashlib.sha256(path.read_bytes()).hexdigest()


def _add_file(session: Session, path: str, sha256: str | None = None) -> int:
    """Insert a File row and return its id (captured before the session closes)."""
    f = File(
        path=path,
        filename=Path(path).name,
        extension=Path(path).suffix.lstrip("."),
        size_bytes=100,
        sha256=sha256,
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


@pytest.fixture(autouse=True)
def _reset_providers_override(monkeypatch):
    """Reset the pipeline test seam so tests do not leak state into each other."""
    monkeypatch.setattr(pipeline_mod, "_providers_override", None)


@pytest.fixture
def config_path(tmp_path: Path) -> Path:
    """A valid config.yaml in a temp dir, pointing at the temp DB."""
    p = tmp_path / "config.yaml"
    p.write_text(
        f"""
local:
  path: {tmp_path}

moc:
  output_dir: {tmp_path / "vault"}

database:
  path: {tmp_path / "test.db"}

semantic:
  enabled: true
  base_url: http://localhost:11434
  llm_model: fake-llm
  embedding_model: fake-embed
  embedding_dimension: {DIM}
""",
        encoding="utf-8",
    )
    return p


@pytest.fixture
def db(tmp_path: Path, config_path: Path):
    """Fresh temp DB per test (vec table at DIM dimensions)."""
    init_db(tmp_path / "test.db", embedding_dimension=DIM)


@pytest.fixture
def runner() -> CliRunner:
    return CliRunner()


def test_knowledge_run_command(
    db: None, config_path: Path, tmp_path: Path, runner: CliRunner
) -> None:
    """`knowledge run` with a fake provider + one eligible file -> exit 0,
    summary printed, record persisted."""
    register(FakeTextProcessor)
    pipeline_mod._providers_override = _make_providers()

    p = tmp_path / "doc.txt"
    p.write_text("hello world", encoding="utf-8")
    with get_session() as session:
        file_id = _add_file(session, str(p), sha256=_sha256_hex(p))

    result = runner.invoke(
        app,
        [
            "knowledge",
            "run",
            "--job",
            "manual",
            "--extensions",
            "txt",
            "--config",
            str(config_path),
        ],
    )

    assert result.exit_code == 0, result.output
    # Summary printed.
    assert "processed" in result.output
    assert "skipped" in result.output
    assert "failed" in result.output

    # Record persisted and linked to the file.
    with get_session() as session:
        rec = session.exec(
            select(KnowledgeRecord).where(KnowledgeRecord.sha256 == _sha256_hex(p))
        ).one()
        rec_id = rec.id  # capture before the session closes (attrs expire on commit)
        assert rec.status == "done"
        link = session.exec(
            select(KnowledgeFile).where(KnowledgeFile.file_id == file_id)
        ).one()
        assert link.record_id == rec_id


def test_knowledge_run_bare_preserves_job_filters(
    db: None, config_path: Path, tmp_path: Path, runner: CliRunner
) -> None:
    """A bare `knowledge run --job NAME` (no flags) must NOT wipe the job's saved
    filters, and the run must use the job's saved scope (not everything).

    Pins the fix for: bare invocation overwrote filters_json to NULL, so a later
    run processed ALL eligible files (scope expansion -> unexpected AI cost).
    """
    register(FakeTextProcessor)
    register(FakeMdProcessor)
    pipeline_mod._providers_override = _make_providers()

    # Two eligible files: one in the job's saved scope (txt), one out of it (md).
    txt_path = tmp_path / "doc.txt"
    txt_path.write_text("hello world", encoding="utf-8")
    md_path = tmp_path / "notes.md"
    md_path.write_text("# notes", encoding="utf-8")

    with get_session() as session:
        _add_file(session, str(txt_path), sha256=_sha256_hex(txt_path))
        _add_file(session, str(md_path), sha256=_sha256_hex(md_path))
        # Job saved with a txt-only scope.
        create_job(session, name="weekly", filters={"extensions": ["txt"]})

    # Bare run: no --extensions / --dirs flags.
    result = runner.invoke(
        app, ["knowledge", "run", "--job", "weekly", "--config", str(config_path)]
    )

    assert result.exit_code == 0, result.output

    # The job's saved filters are NOT wiped to NULL.
    with get_session() as session:
        job = session.exec(select(SemanticJob).where(SemanticJob.name == "weekly")).one()
        assert job.filters_json is not None, "bare run wiped the job's saved filters"
        assert json.loads(job.filters_json) == {"extensions": ["txt"]}

    # The run used the saved scope: txt file processed, md file left untouched.
    with get_session() as session:
        assert (
            session.exec(
                select(KnowledgeRecord).where(KnowledgeRecord.sha256 == _sha256_hex(txt_path))
            ).first()
            is not None
        ), "in-scope txt file should have been processed"
        assert (
            session.exec(
                select(KnowledgeRecord).where(KnowledgeRecord.sha256 == _sha256_hex(md_path))
            ).first()
            is None
        ), "out-of-scope md file must NOT be processed under the saved txt scope"


def test_knowledge_status_command(
    db: None, config_path: Path, runner: CliRunner
) -> None:
    """`knowledge status` -> exit 0, prints job/run state."""
    with get_session() as session:
        job = create_job(session, "manual")
        start_run(session, job)  # left 'running' so status has a run to report
    result = runner.invoke(app, ["knowledge", "status", "--config", str(config_path)])

    assert result.exit_code == 0, result.output
    # Job name and its last run status are printed.
    assert "manual" in result.output
    assert "running" in result.output


def test_knowledge_list_command(
    db: None, config_path: Path, runner: CliRunner
) -> None:
    """`knowledge list --limit 5` -> exit 0, lists records."""
    with get_session() as session:
        rec = KnowledgeRecord(
            knowledge_id="kn_test1234567890",
            sha256="a" * 64,
            title="Listed Record",
            status="done",
            processed_at="2026-01-01T00:00:00+00:00",
        )
        session.add(rec)
        session.commit()

    result = runner.invoke(
        app, ["knowledge", "list", "--limit", "5", "--config", str(config_path)]
    )

    assert result.exit_code == 0, result.output
    # The record's title and status are listed.
    assert "Listed Record" in result.output
    assert "done" in result.output


def test_init_db_from_config_creates_vec_table_when_semantic_enabled(
    tmp_path: Path,
) -> None:
    """I-1: _init_db_from_config threads the embedding dimension so the production
    vec_knowledge table is created (not only in tests)."""
    import re
    import sqlite3

    from mediactl.cli import _init_db_from_config
    from mediactl.config import load_config

    # Fresh DB path (NOT the `db` fixture's) so we prove _init_db_from_config
    # itself creates the table.
    fresh = tmp_path / "fresh.db"
    p = tmp_path / "cfg_enabled.yaml"
    p.write_text(
        f"""
local:
  path: {tmp_path}

moc:
  output_dir: {tmp_path / "vault"}

database:
  path: {fresh}

semantic:
  enabled: true
  base_url: http://localhost:11434
  llm_model: fake-llm
  embedding_model: fake-embed
  embedding_dimension: {DIM}
""",
        encoding="utf-8",
    )
    cfg = load_config(p)
    _init_db_from_config(cfg)

    conn = sqlite3.connect(fresh)
    try:
        row = conn.execute(
            "SELECT sql FROM sqlite_master WHERE name='vec_knowledge'"
        ).fetchone()
    finally:
        conn.close()
    assert row is not None, "vec_knowledge table was not created in production"
    m = re.search(r"float\[(\d+)\]", row[0])
    assert m and int(m.group(1)) == DIM


def test_init_db_from_config_skips_vec_table_when_semantic_disabled(
    tmp_path: Path,
) -> None:
    """I-1 (negative): a non-semantic deployment must not create vec_knowledge nor
    require sqlite-vec."""
    import sqlite3

    from mediactl.cli import _init_db_from_config
    from mediactl.config import load_config

    fresh = tmp_path / "fresh2.db"
    p = tmp_path / "cfg_disabled.yaml"
    p.write_text(
        f"""
local:
  path: {tmp_path}

moc:
  output_dir: {tmp_path / "vault"}

database:
  path: {fresh}

semantic:
  enabled: false
""",
        encoding="utf-8",
    )
    cfg = load_config(p)
    _init_db_from_config(cfg)

    conn = sqlite3.connect(fresh)
    try:
        row = conn.execute(
            "SELECT name FROM sqlite_master WHERE name='vec_knowledge'"
        ).fetchone()
    finally:
        conn.close()
    assert row is None, "vec_knowledge must not be created when semantic is disabled"


def test_knowledge_run_recovers_stuck_run_from_prior_crash(
    db: None, config_path: Path, tmp_path: Path, runner: CliRunner
) -> None:
    """I-2 (entry reconcile): a run left 'running' by a prior crash must not block
    the next `knowledge run` — it is reconciled to interrupted and a new run starts."""
    register(FakeTextProcessor)
    pipeline_mod._providers_override = _make_providers()

    p = tmp_path / "doc.txt"
    p.write_text("hello world", encoding="utf-8")

    with get_session() as session:
        file_id = _add_file(session, str(p), sha256=_sha256_hex(p))
        job = create_job(session, "manual")
        stuck_run = start_run(session, job)  # left 'running' (simulates a crash)
        stuck_id = stuck_run.id
        session.add(
            SemanticAssetState(
                file_id=file_id,
                status="processing",
                updated_at="2026-01-01T00:00:00+00:00",
            )
        )
        session.commit()

    # Without the entry reconcile, start_run would raise SemanticJobAlreadyRunning
    # and exit 1. With it, the stuck run is cleared and a new one starts cleanly.
    result = runner.invoke(
        app, ["knowledge", "run", "--job", "manual", "--config", str(config_path)]
    )

    assert result.exit_code == 0, result.output

    with get_session() as session:
        stuck = session.get(SemanticJobRun, stuck_id)
        assert stuck.status == "interrupted", (
            f"prior crashed run should be reconciled to interrupted, got {stuck.status}"
        )


def test_knowledge_run_marks_run_interrupted_on_pipeline_crash(
    db: None, config_path: Path, tmp_path: Path, runner: CliRunner, monkeypatch
) -> None:
    """I-2 (crash handling): if run_pipeline raises, the run must be marked
    interrupted (not left stuck 'running') and the error re-raised."""
    register(FakeTextProcessor)

    def _boom(session_factory, providers=None, job_id=None):
        raise RuntimeError("simulated pipeline crash")

    monkeypatch.setattr(pipeline_mod, "run_pipeline", _boom)
    pipeline_mod._providers_override = _make_providers()

    p = tmp_path / "doc.txt"
    p.write_text("hello world", encoding="utf-8")
    with get_session() as session:
        _add_file(session, str(p), sha256=_sha256_hex(p))

    result = runner.invoke(
        app, ["knowledge", "run", "--job", "manual", "--config", str(config_path)]
    )

    # Non-zero exit (the error is re-raised), and the run is NOT stuck 'running'.
    assert result.exit_code != 0, result.output

    with get_session() as session:
        run = session.exec(
            select(SemanticJobRun).order_by(SemanticJobRun.started_at.desc())  # type: ignore[attr-defined]
        ).first()
        assert run is not None and run.status == "interrupted", (
            f"crashed run should be interrupted, got {run.status if run else None}"
        )


def test_webapp_lifespan_reconciles_interrupted_run(
    db: None, config_path: Path, tmp_path: Path
) -> None:
    """Webapp startup reconciles an interrupted run (Review Focus #4 wiring)."""
    from fastapi.testclient import TestClient

    from mediactl.webapp import create_app_from_config

    p = tmp_path / "doc.txt"
    p.write_text("hello world", encoding="utf-8")

    with get_session() as session:
        file_id = _add_file(session, str(p), sha256=_sha256_hex(p))
        job = create_job(session, "manual")
        start_run(session, job)  # left 'running' (simulates interruption)
        session.add(
            SemanticAssetState(
                file_id=file_id,
                status="processing",
                updated_at="2026-01-01T00:00:00+00:00",
            )
        )
        session.commit()

    app = create_app_from_config(config_path)
    # Entering the TestClient context runs the lifespan startup (and shutdown).
    with TestClient(app):
        pass

    with get_session() as session:
        run = session.exec(select(SemanticJobRun)).first()
        assert run is not None and run.status == "interrupted"
        state = session.exec(
            select(SemanticAssetState).where(SemanticAssetState.file_id == file_id)
        ).one()
        assert state.status == "interrupted"
