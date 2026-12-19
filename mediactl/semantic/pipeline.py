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

Minimal semantic pipeline (phase 01): the per-asset flow plus no-op hooks for
relationship retrieval/validation (stages 6-7, implemented in phase 03).

For each eligible file the pipeline:
  1. claims the per-asset lock (atomic; a lost claim means another worker has
     it, so the asset is skipped),
  2. computes sha256 (streamed in 1 MiB chunks) when the index has none,
  3. reuses an existing knowledge record for the same sha256 (duplicate reuse:
     link the file, no provider calls),
  4. analyses content through the extension's processor hook (`analyse_file`)
     (schema-invalid AI output raises ValidationError here),
  5. embeds the text and checks the vector dimension against the configured
     embedding model,
  then persists in ONE transaction: the KnowledgeRecord (status 'done'), the
  KnowledgeFile link, the vec row, and the asset's last_hash. release_asset(done)
  follows.

Setting ``SemanticAssetState.last_hash`` in the persist transaction is what makes
an unchanged file skip on re-run: ``eligible_files`` excludes a file only when it
is 'done' with ``last_hash == coalesce(File.sha256, File.md5)``. The pipeline does
NOT write back to ``File.sha256`` — that column is owned by scan/dedupe, which
re-hashes changed files before the pipeline runs. Writing a computed hash back
here would make ``eligible_files`` trust a possibly-stale DB value and wrongly skip
a file whose content changed since the last scan. A file with no stored hash at all
stays re-eligible (it cannot be confirmed unchanged), which is the safe default.

Any exception during the per-asset stages marks the asset failed (never aborts
the run) — per-asset failure isolation. File contents are untrusted data: they
only ever reach the LLM inside <data>...</data> delimiters (the processor's job)
and are never concatenated into code, paths, or commands. The pipeline never
writes to original files — DB only.

All knowledge-base writes go through the caller's session factory (WAL, single
writer). Timestamps follow mediactl/jobs.py::_now() (UTC ISO-8601).
"""
from __future__ import annotations

import hashlib
import json
import struct
from collections.abc import Callable
from datetime import UTC, datetime
from pathlib import Path

import structlog
from sqlalchemy import text
from sqlmodel import Session, select

from mediactl.db.models import File
from mediactl.semantic.clustering import cluster_records
from mediactl.semantic.consolidation import consolidate_insights, sync_staleness
from mediactl.semantic.discovery import discover_relationships
from mediactl.semantic.entities import resolve_entities
from mediactl.semantic.jobs import claim_asset, eligible_files, release_asset
from mediactl.semantic.models import (
    KnowledgeFile,
    KnowledgeRecord,
    SemanticAssetState,
    load_vec_extension,
)
from mediactl.semantic.processors import processor_for
from mediactl.semantic.providers import Providers
from mediactl.semantic.refinement import refine_relationships
from mediactl.semantic.relationships import generate_candidates, validate_relationships

log = structlog.get_logger()

# Streaming hash chunk size: 1 MiB keeps large files out of memory.
_HASH_CHUNK = 1024 * 1024

# Module-level test seam (Task 7's CLI relies on this): when set, run_pipeline
# uses these providers instead of building them from config. Tests inject fake
# providers here so no real AI server is needed. Reset to None after use.
_providers_override: Providers | None = None


def _now() -> str:
    """UTC ISO-8601 timestamp (same convention as mediactl/jobs.py::_now)."""
    return datetime.now(tz=UTC).isoformat()


def _sha256_of(path: Path) -> str:
    """Stream a file through hashlib.sha256 in 1 MiB chunks (no full read)."""
    h = hashlib.sha256()
    with path.open("rb") as f:
        while chunk := f.read(_HASH_CHUNK):
            h.update(chunk)
    return h.hexdigest()


def _text_to_embed(analysis) -> str:
    """The text that gets embedded for a record.

    Prefers the analysis summary, falls back to description, then title; an
    empty string is a last resort so the embed call always has input.
    """
    return analysis.summary or analysis.description or analysis.title or ""


def _effective_hash(file: File) -> str | None:
    """The file's effective hash, exactly as ``eligible_files`` computes it.

    Mirrors the SQL ``coalesce(File.sha256, File.md5)``: sha256 with an md5
    fallback, None when the index has no hash at all. Storing this (not always
    sha256) as last_hash is what makes an md5-only file skip on re-run.
    """
    return file.sha256 if file.sha256 is not None else file.md5


def _set_asset_last_hash(session: Session, file_id: int, sha256: str) -> None:
    """Set the asset's last_hash (look up or create the state row).

    This is what makes an unchanged file skip on re-run (see module docstring).
    """
    state = session.exec(
        select(SemanticAssetState).where(SemanticAssetState.file_id == file_id)
    ).first()
    if state is None:
        state = SemanticAssetState(file_id=file_id, status="processing", updated_at=_now())
        session.add(state)
    state.last_hash = sha256


def _persist(
    session: Session,
    file_id: int,
    sha256: str,
    last_hash: str | None,
    analysis,
    vector: list[float],
    model_name: str,
    processor_version: str | None,
) -> int:
    """Persist record + link + vec row + last_hash in ONE transaction.

    Returns the new KnowledgeRecord id. The whole thing is a single
    session.commit(), so either all of it lands or none does. The asset's
    last_hash is set here (release_asset has no such parameter) — that is what
    makes an unchanged file skip on the next run.

    ``sha256`` is the real content hash stored on the record; ``last_hash`` is
    the file's *effective* hash (coalesce(sha256, md5)) that eligible_files
    compares against. They differ for an md5-only file (sha256 NULL): the record
    keeps the computed sha256, but last_hash must be the md5 or eligible_files
    would never match it and reprocess the file every run.
    """
    now = _now()

    # Staleness (REVIEW FOCUS #5): if this file had a prior record for an old
    # hash, mark it stale before inserting the new one.
    prior = session.exec(
        select(KnowledgeFile).where(KnowledgeFile.file_id == file_id)
    ).first()
    if prior is not None:
        old_record = session.get(KnowledgeRecord, prior.record_id)
        if old_record is not None and old_record.sha256 != sha256:
            old_record.status = "stale"

    record = KnowledgeRecord(
        knowledge_id="kn_" + sha256[:16],
        sha256=sha256,
        title=analysis.title,
        description=analysis.description,
        summary=analysis.summary,
        topics=json.dumps(analysis.topics) if analysis.topics else None,
        entities_json=(
            json.dumps([e.model_dump() for e in analysis.entities])
            if analysis.entities
            else None
        ),
        dates_json=json.dumps(analysis.dates) if analysis.dates else None,
        locations_json=(
            json.dumps(analysis.locations) if analysis.locations else None
        ),
        model_name=model_name,
        processor_version=processor_version,
        status="done",
        processed_at=now,
    )
    session.add(record)
    session.flush()  # assign record.id for the link + vec rowid

    session.add(KnowledgeFile(file_id=file_id, record_id=record.id))

    # vec row: float32 little-endian BLOB, rowid = record.id (the documented
    # sqlite-vec encoding). The dimension was already checked by the caller.
    # The sqlite-vec extension is per-connection: load it on this session's
    # connection before touching vec_knowledge (a no-op if already loaded).
    load_vec_extension(session.connection().connection.dbapi_connection)
    blob = struct.pack(f"<{len(vector)}f", *vector)
    session.execute(
        text("INSERT INTO vec_knowledge (rowid, embedding) VALUES (:rid, :emb)"),
        {"rid": record.id, "emb": blob},
    )

    # Store the file's *effective* hash (not always sha256) so eligible_files'
    # coalesce(sha256, md5) comparison matches on the next run. None (no index
    # hash at all) leaves last_hash unset -> stays re-eligible, the safe default.
    if last_hash is not None:
        _set_asset_last_hash(session, file_id, last_hash)

    session.commit()
    return record.id


def _process_asset(
    session_factory: Callable[[], Session],
    providers: Providers,
    file: File,
    top_k: int = 10,
    similarity_threshold: float = 0.5,
) -> str:
    """Run the per-asset flow for one eligible file.

    Returns 'processed' | 'skipped' | 'failed'. The per-asset body is contained
    here so one asset's exception never aborts the whole run (REVIEW FOCUS #2).
    """
    file_id = file.id

    # The file's effective hash (coalesce(sha256, md5)) — what eligible_files
    # compares last_hash against. Stored as last_hash so an unchanged file (of
    # either hash kind) skips on the next run. None when no index hash exists.
    last_hash = _effective_hash(file)

    with session_factory() as session:
        # Stage 1: claim the per-asset lock. A lost claim means another worker
        # has it — skip this asset.
        if not claim_asset(session, file_id):
            return "skipped"

    try:
        # Stage 2: compute sha256 when the index has none. A missing/unreadable
        # file is a failure (we cannot hash what we cannot read). The computed
        # value is used for this run only — File.sha256 stays owned by scan/dedupe.
        sha256 = file.sha256
        if sha256 is None:
            try:
                sha256 = _sha256_of(Path(file.path))
            except OSError as exc:
                with session_factory() as session:
                    release_asset(session, file_id, "failed", error=str(exc))
                return "failed"

        with session_factory() as session:
            # Stage 3: duplicate reuse — an existing record for this sha256 is
            # linked to the file with no provider calls.
            existing = session.exec(
                select(KnowledgeRecord).where(KnowledgeRecord.sha256 == sha256)
            ).first()
            if existing is not None:
                session.add(KnowledgeFile(file_id=file_id, record_id=existing.id))
                if last_hash is not None:
                    _set_asset_last_hash(session, file_id, last_hash)
                # release_asset commits the link + last_hash + terminal status.
                release_asset(session, file_id, "done", record_id=existing.id)
                return "skipped"

        # Stage 4: analyse through the extension's processor. The hook returns
        # None when there is nothing to analyse (empty text, or an image with no
        # vision model) -> skip. Schema-invalid LLM output raises ValidationError.
        processor = processor_for(file.extension or "")
        if processor is None:
            with session_factory() as session:
                release_asset(session, file_id, "skipped")
            return "skipped"

        analysis = processor.analyse_file(Path(file.path), providers)  # may raise ValidationError
        if analysis is None:
            with session_factory() as session:
                release_asset(session, file_id, "skipped")
            return "skipped"

        # Stage 5: embed with dimension check (REVIEW FOCUS #3).
        vector = providers.embedding.embed([_text_to_embed(analysis)])[0]
        if len(vector) != providers.embedding.dimension:
            with session_factory() as session:
                release_asset(
                    session, file_id, "failed", error="embedding dimension mismatch"
                )
            return "failed"

        # Persist in ONE transaction (record + link + vec row + last_hash).
        with session_factory() as session:
            record_id = _persist(
                session,
                file_id,
                sha256,
                last_hash,
                analysis,
                vector,
                model_name=providers.llm.name,
                processor_version=getattr(processor, "version", None),
            )

        # Stages 6-7 (phase 03): entity resolution for the new record, then
        # bounded retrieval of candidate related records and LLM validation.
        with session_factory() as session:
            rec = session.get(KnowledgeRecord, record_id)
            entities = (
                json.loads(rec.entities_json)
                if rec is not None and rec.entities_json
                else None
            )
            resolve_entities(session, record_id, entities)
            candidates = generate_candidates(
                session,
                record_id,
                vector,
                top_k=top_k,
                similarity_threshold=similarity_threshold,
            )
            # Only ask the LLM to validate when there is something to validate:
            # with no retrieved candidates there are no possible edges, and an
            # empty-candidate prompt would be a wasted LLM call. (This keeps the
            # per-asset LLM-call count at one for a record with no neighbours,
            # which the phase-01/02 pipeline tests rely on.)
            if candidates:
                validate_relationships(session, record_id, candidates, providers.llm)

        with session_factory() as session:
            release_asset(session, file_id, "done", record_id=record_id)
        return "processed"

    except Exception as exc:  # per-asset failure isolation (REVIEW FOCUS #2)
        log.warning("pipeline.asset_failed", file_id=file_id, error=str(exc))
        with session_factory() as session:
            release_asset(session, file_id, "failed", error=str(exc))
        return "failed"


def run_pipeline(
    session_factory: Callable[[], Session],
    providers: Providers | None = None,
    job_id: int | None = None,
) -> dict:
    """Run the minimal semantic pipeline over all eligible files.

    Args:
        session_factory: zero-arg callable returning a fresh Session, so each
            asset gets its own transaction and the pipeline can open/close per
            asset.
        providers: concrete model instances. When None, the module-level test
            seam ``_providers_override`` is consulted; if that is also None,
            providers are built from config (the production path).
        job_id: optional semantic-job id; when given, the job's filters_json is
            applied to eligible_files.

    Returns:
        {"processed": int, "skipped": int, "failed": int}
    """
    top_k = 10
    similarity_threshold = 0.5
    if providers is None:
        if _providers_override is not None:
            providers = _providers_override
        else:
            from mediactl.config import load_config
            from mediactl.semantic.providers import build_providers

            cfg = load_config(Path("config.yaml"))
            providers = build_providers(cfg)
            top_k = cfg.semantic.top_k
            similarity_threshold = cfg.semantic.similarity_threshold

    filters: dict | None = None
    if job_id is not None:
        from mediactl.semantic.models import SemanticJob

        with session_factory() as session:
            job = session.get(SemanticJob, job_id)
            if job is not None and job.filters_json:
                filters = json.loads(job.filters_json)

    with session_factory() as session:
        files = eligible_files(session, filters)

    counts = {"processed": 0, "skipped": 0, "failed": 0}
    for file in files:
        outcome = _process_asset(
            session_factory, providers, file, top_k=top_k, similarity_threshold=similarity_threshold
        )
        counts[outcome] += 1

    # Final collection-level sweeps (phase 03 discovery + phase 05): each runs in
    # its own session, and a failure in any one is logged without failing the run —
    # consistent with per-asset isolation. sync_staleness runs FIRST so stale
    # records drop out of discovery/clustering/refinement.
    try:
        with session_factory() as s:
            sync_staleness(s)
    except Exception as exc:  # noqa: BLE001 - staleness sync is best-effort
        log.warning("pipeline.sync_failed", error=str(exc))

    # Bounded discovery sweep (phase 03): find cross-record associations the
    # per-asset pass may have missed.
    try:
        with session_factory() as s:
            discover_relationships(s, providers)
    except Exception as exc:  # noqa: BLE001 - discovery is best-effort
        log.warning("pipeline.discovery_failed", error=str(exc))

    try:
        with session_factory() as s:
            cluster_records(s, providers)
    except Exception as exc:  # noqa: BLE001 - clustering is best-effort
        log.warning("pipeline.clustering_failed", error=str(exc))

    try:
        with session_factory() as s:
            refine_relationships(s, providers)
    except Exception as exc:  # noqa: BLE001 - refinement is best-effort
        log.warning("pipeline.refinement_failed", error=str(exc))

    try:
        with session_factory() as s:
            consolidate_insights(s, providers)
    except Exception as exc:  # noqa: BLE001 - consolidation is best-effort
        log.warning("pipeline.consolidation_failed", error=str(exc))

    log.info(
        "pipeline.completed",
        processed=counts["processed"],
        skipped=counts["skipped"],
        failed=counts["failed"],
    )
    return counts
