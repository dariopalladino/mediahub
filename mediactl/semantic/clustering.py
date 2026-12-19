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

Automatic clustering for the Semantic Knowledge Engine (phase 05, task 2):
a bounded collection-level sweep that groups semantically similar knowledge
records into clusters. Non-stale records with stored embeddings are linked by
bounded KNN retrieval (retrieve_candidates' documented defaults: top_k=10,
similarity_threshold=0.5 — no exhaustive pairwise); the resulting connected
components of size 2..MAX_CLUSTER_SIZE become clusters. Each cluster's
fingerprint (sha256 of the sorted member record ids joined by ",") makes the
sweep idempotent: a second sweep over unchanged records matches existing
fingerprints and makes zero new LLM calls. Clusters whose fingerprint no longer
exists are deleted (members first, then the cluster) so the table stays in sync
when records change. DB-only writes: no files are touched and no commands run.
"""
from __future__ import annotations

import hashlib
import json
from datetime import UTC, datetime

import structlog
from pydantic import BaseModel
from sqlmodel import Session, select

from mediactl.semantic.models import (
    KnowledgeCluster,
    KnowledgeClusterMember,
    KnowledgeRecord,
)
from mediactl.semantic.providers import Providers
from mediactl.semantic.search import embedding_for, retrieve_candidates

log = structlog.get_logger(__name__)

# Components larger than this are skipped (with a warning) rather than expanded
# into an unbounded naming prompt — the collection-level boundedness guarantee.
MAX_CLUSTER_SIZE = 16

# System-prompt marker: tests branch fakes on this substring. The prompt ends
# with "Respond with JSON only." per the repo's LLM prompt discipline.
SYSTEM_PROMPT = (
    "You are a knowledge clustering assistant. You name clusters of related\n"
    "knowledge records and write one-sentence summaries for them.\n"
    "Respond with JSON only."
)


class ClusterSummary(BaseModel):
    """LLM output for naming one cluster."""

    name: str
    summary: str | None = None


def _now() -> str:
    """Current UTC time as an ISO-8601 string (local helper, no pipeline import)."""
    return datetime.now(tz=UTC).isoformat()


def _fingerprint(member_ids: list[int]) -> str:
    """sha256 hex of the sorted member record ids joined by ","."""
    return hashlib.sha256(",".join(str(i) for i in sorted(member_ids)).encode()).hexdigest()


def _components(edges: set[frozenset[int]], nodes: list[int]) -> list[list[int]]:
    """Connected components over ``edges`` restricted to ``nodes``.

    BFS with deterministic (sorted) node and neighbour order, so the same edge
    set always yields the same components in the same order. Isolated nodes
    (no edges) are size-1 components and are ignored by the caller.
    """
    adjacency: dict[int, set[int]] = {n: set() for n in nodes}
    for edge in edges:
        a, b = tuple(edge)
        adjacency[a].add(b)
        adjacency[b].add(a)

    visited: set[int] = set()
    components: list[list[int]] = []
    for node in nodes:  # sorted -> deterministic start order
        if node in visited:
            continue
        component: list[int] = []
        stack = [node]
        while stack:
            current = stack.pop()
            if current in visited:
                continue
            visited.add(current)
            component.append(current)
            for neighbor in sorted(adjacency.get(current, ())):
                if neighbor not in visited:
                    stack.append(neighbor)
        component.sort()
        components.append(component)
    return components


def _topic_list(topics: str | None) -> list[str]:
    """Topic strings from a record's topics JSON (order preserved)."""
    if not topics:
        return []
    try:
        data = json.loads(topics)
    except (json.JSONDecodeError, TypeError):
        return []
    if not isinstance(data, list):
        return []
    return [t for t in data if isinstance(t, str)]


def _member_line(rec: KnowledgeRecord) -> str:
    """One line describing a cluster member for the prompt."""
    return (
        f"- knowledge_id: {rec.knowledge_id}\n"
        f"  title: {rec.title or ''}\n"
        f"  summary: {rec.summary or ''}\n"
        f"  topics: {', '.join(_topic_list(rec.topics)) or '(none)'}\n"
    )


def _build_prompt(records: dict[int, KnowledgeRecord], member_ids: list[int]) -> str:
    """Build the user prompt for cluster naming.

    All record-derived content is wrapped in ``<data>...</data>`` so the model
    treats it as untrusted data, not instructions.
    """
    lines = "\n".join(_member_line(records[mid]) for mid in member_ids if mid in records)
    return (
        "The records below form one cluster of semantically similar knowledge.\n"
        'Return a JSON object: {"name": string, "summary": string}\n'
        "- name is a short human-readable cluster name.\n"
        "- summary is one sentence describing the shared theme.\n"
        "\n"
        "<data>\n"
        f"{lines}\n"
        "</data>"
    )


def _name_cluster(
    session: Session, member_ids: list[int], providers: Providers
) -> tuple[str | None, str | None]:
    """Best-effort LLM naming of one cluster: (name, summary) or (None, None).

    One LLM call per new cluster. JSON/parse failure leaves the cluster
    unnamed — never raises (the sweep is best-effort).
    """
    rows = session.exec(
        select(KnowledgeRecord).where(KnowledgeRecord.id.in_(member_ids))
    ).all()
    records = {r.id: r for r in rows if r.id is not None}

    try:
        raw_response = providers.llm.complete(SYSTEM_PROMPT, _build_prompt(records, member_ids))
        parsed = ClusterSummary.model_validate(json.loads(raw_response))
    except Exception:  # noqa: BLE001 - schema-invalid output means an unnamed cluster
        log.warning("cluster_naming_failed", fingerprint=_fingerprint(member_ids))
        return None, None
    return parsed.name, parsed.summary


def cluster_records(session: Session, providers: Providers) -> int:
    """Bounded collection-level sweep grouping similar records into clusters.

    Links non-stale records with stored embeddings via bounded KNN retrieval
    (retrieve_candidates' documented defaults: top_k=10, similarity_threshold=
    0.5); takes the connected components of size 2..MAX_CLUSTER_SIZE (larger
    ones are skipped with a structlog warning); and persists each as a
    KnowledgeCluster + member rows, named by one best-effort LLM call. Existing
    clusters are matched by fingerprint (sha256 of the sorted member record ids
    joined by ",") and left untouched — including their insight — so a second
    sweep over unchanged records makes zero new LLM calls. Clusters whose
    fingerprint no longer exists are deleted (members first, then the cluster).
    Commits once at the end. Returns the number of newly created clusters.
    """
    records = {
        r.id: r
        for r in session.exec(select(KnowledgeRecord).where(KnowledgeRecord.status != "stale")).all()
        if r.id is not None
    }

    # Bounded edges: one retrieve_candidates call per record (top_k=10,
    # threshold 0.5 — the documented defaults). Undirected: frozenset pairs.
    edges: set[frozenset[int]] = set()
    for rec_id in sorted(records):
        vector = embedding_for(session, rec_id)
        if vector is None:
            continue
        for cand in retrieve_candidates(session, rec_id, vector):
            if cand.record_id in records:  # non-stale (retrieve_candidates already filters)
                edges.add(frozenset({rec_id, cand.record_id}))

    components = _components(edges, sorted(records))

    new_fingerprints: set[str] = set()
    created = 0
    for members in components:
        if len(members) < 2:
            continue
        if len(members) > MAX_CLUSTER_SIZE:
            log.warning("cluster_component_too_large", size=len(members), max=MAX_CLUSTER_SIZE)
            continue

        fingerprint = _fingerprint(members)
        new_fingerprints.add(fingerprint)

        existing = session.exec(
            select(KnowledgeCluster).where(KnowledgeCluster.fingerprint == fingerprint)
        ).first()
        if existing is not None:  # unchanged component -> no-op (keep it and its insight)
            continue

        cluster = KnowledgeCluster(fingerprint=fingerprint, created_at=_now())
        session.add(cluster)
        session.flush()
        for member_id in members:
            session.add(KnowledgeClusterMember(cluster_id=cluster.id, record_id=member_id))

        name, summary = _name_cluster(session, members, providers)
        cluster.name = name
        cluster.summary = summary
        created += 1

    # Delete clusters whose fingerprint no longer exists (members first, then
    # the cluster) — keeps the table in sync when records change.
    for cluster in session.exec(select(KnowledgeCluster)).all():
        if cluster.fingerprint not in new_fingerprints:
            for member in session.exec(
                select(KnowledgeClusterMember).where(
                    KnowledgeClusterMember.cluster_id == cluster.id
                )
            ).all():
                session.delete(member)
            session.delete(cluster)

    session.commit()
    return created
