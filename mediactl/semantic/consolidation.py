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

Knowledge consolidation for the Semantic Knowledge Engine (phase 05, task 4):
a bounded collection-level sweep with two halves. The staleness sync is purely
mechanical (no LLM): a non-stale record stays "done" only if at least one of
its linked files supports it — the file row exists and either has no index
hash at all (unverifiable, safe default mirroring the pipeline) or its
SemanticAssetState is "done" with last_hash matching the file's effective hash.
A record whose linked files no longer support it is marked "stale". The insight
synthesis pass has the LLM write one insight per cluster that still lacks one
and has at least two members. Schema-invalid LLM output leaves the insight
None and the sweep continues — it never raises. DB-only writes: no files are
touched and no commands run.
"""
from __future__ import annotations

import structlog
from pydantic import BaseModel, Field
from sqlmodel import Session, select

from mediactl.db.models import File
from mediactl.semantic.models import (
    KnowledgeCluster,
    KnowledgeClusterMember,
    KnowledgeFile,
    KnowledgeRecord,
    SemanticAssetState,
)
from mediactl.semantic.providers import Providers

log = structlog.get_logger(__name__)


class ConsolidationInsight(BaseModel):
    """The LLM's synthesized insight for one knowledge cluster."""

    insight: str
    confidence: float = Field(ge=0.0, le=1.0)


def _file_supports_record(session: Session, file_id: int) -> bool:
    """Whether one linked file supports its record.

    A link supports the record iff the File row exists AND (its effective hash
    ``coalesce(sha256, md5)`` is None — unverifiable, safe default mirroring
    the pipeline — OR a SemanticAssetState row exists with status "done" and
    last_hash equal to the effective hash). A missing File row does not support.
    """
    file_row = session.get(File, file_id)
    if file_row is None:
        return False

    effective_hash = file_row.sha256 or file_row.md5
    if effective_hash is None:
        return True

    state = session.get(SemanticAssetState, file_id)
    return (
        state is not None
        and state.status == "done"
        and state.last_hash == effective_hash
    )


def sync_staleness(session: Session) -> int:
    """Mechanical staleness sweep (no LLM): mark unsupported records stale.

    For each non-stale KnowledgeRecord, checks every one of its KnowledgeFile
    links: if ANY link supports the record (see :func:`_file_supports_record`)
    the record stays "done"; otherwise it is marked "stale". A non-stale record
    with no linked files at all has no supporting file and is marked stale.
    Commits once; returns the count of records marked stale.
    """
    records = session.exec(
        select(KnowledgeRecord).where(KnowledgeRecord.status != "stale")
    ).all()

    marked = 0
    for rec in records:
        links = session.exec(
            select(KnowledgeFile).where(KnowledgeFile.record_id == rec.id)
        ).all()

        supported = any(_file_supports_record(session, link.file_id) for link in links)
        if not supported:
            rec.status = "stale"
            marked += 1

    if marked:
        session.commit()

    return marked


def _build_insight_prompt(cluster: KnowledgeCluster, records: list[KnowledgeRecord]) -> str:
    """Build the user prompt for one cluster's insight synthesis.

    All record-derived content is wrapped in ``<data>...</data>`` so the model
    treats it as untrusted data, not instructions. The prompt asks for a single
    JSON object with the insight and a confidence in [0, 1].
    """
    blocks = "\n".join(
        f"- knowledge_id: {rec.knowledge_id}\n"
        f"  title: {rec.title or ''}\n"
        f"  summary: {rec.summary or ''}\n"
        f"  topics: {rec.topics or '[]'}"
        for rec in records
    )
    return (
        "You are a knowledge consolidation assistant. Below is one cluster of\n"
        "semantically related knowledge records.\n"
        "Write a single concise insight that captures what these records have in\n"
        "common, and how confident you are that the insight is well supported.\n"
        "\n"
        "Return a JSON object with keys:\n"
        '  {"insight": string, "confidence": number}\n'
        "- insight is a short non-empty sentence or two.\n"
        "- confidence is a number between 0.0 and 1.0.\n"
        "Respond with JSON only — no prose, no markdown fences.\n"
        "\n"
        "<data>\n"
        f"{blocks}\n"
        "</data>"
    )


def consolidate_insights(session: Session, providers: Providers) -> int:
    """Bounded sweep synthesizing one insight per insight-less cluster.

    Selects KnowledgeCluster rows with insight None ordered by id; clusters
    with fewer than two members are skipped. For each remaining cluster it loads
    the member records, asks the LLM for an insight and confidence, and on a
    valid response stores both on the cluster. Schema-invalid LLM output leaves
    the insight None and the sweep continues — it never raises. Commits once;
    returns the count of insights synthesized.
    """
    clusters = session.exec(
        select(KnowledgeCluster)
        .where(KnowledgeCluster.insight.is_(None))  # type: ignore[union-attr]
        .order_by(KnowledgeCluster.id)
    ).all()

    synthesized = 0
    for cluster in clusters:
        members = session.exec(
            select(KnowledgeClusterMember).where(
                KnowledgeClusterMember.cluster_id == cluster.id
            )
        ).all()
        if len(members) < 2:
            continue

        records = [
            session.get(KnowledgeRecord, member.record_id)
            for member in members
        ]
        records = [rec for rec in records if rec is not None]
        if len(records) < 2:
            log.warning(
                "consolidation_missing_members",
                cluster_id=cluster.id,
                member_count=len(members),
            )
            continue

        user_prompt = _build_insight_prompt(cluster, records)

        try:
            raw_response = providers.llm.complete(
                "You are a precise knowledge consolidation assistant.\n"
                "Respond with JSON only.",
                user_prompt,
            )
        except Exception as exc:  # noqa: BLE001 - per-item LLM failure means skip
            log.warning(
                "consolidation_llm_failed", cluster_id=cluster.id, error=str(exc)
            )
            continue

        try:
            insight = ConsolidationInsight.model_validate_json(raw_response)
        except Exception as exc:  # noqa: BLE001 - schema-invalid output means skip
            log.warning(
                "consolidation_invalid_response", cluster_id=cluster.id, error=str(exc)
            )
            continue

        cluster.insight = insight.insight
        cluster.insight_confidence = insight.confidence
        synthesized += 1

    if synthesized:
        session.commit()

    return synthesized
