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

Read-only query layer for the semantic knowledge base (phase 04, task 1).

This is the single source of truth for both the MCP tools and the web
Knowledge endpoints: every function takes an existing :class:`Session`, opens
no new one, and performs pure reads — it never writes to the database or to
any file. All return values are plain JSON-safe dicts/lists.
"""
from __future__ import annotations

import json

from sqlalchemy import text
from sqlmodel import Session, select

from mediactl.db.models import File
from mediactl.semantic.models import (
    Entity,
    KnowledgeEntity,
    KnowledgeFile,
    KnowledgeRecord,
    Relationship,
)


def _normalize(name: str) -> str:
    """Canonical key for an entity name.

    Mirrors ``mediactl.semantic.entities.normalize_name`` EXACTLY
    (strip + lower, no internal-whitespace collapsing) so lookups match how
    canonical Entity rows were stored.
    """
    return name.strip().lower()


def _json_list(raw: str | None) -> list:
    """Parse a JSON-encoded list column; None/empty/malformed yields []."""
    if not raw:
        return []
    try:
        value = json.loads(raw)
    except (TypeError, ValueError):
        return []
    return value if isinstance(value, list) else []


def _record_files(session: Session, record_id: int) -> list[dict]:
    """Files linked to one record via KnowledgeFile, as {id, path, extension}."""
    links = session.exec(
        select(KnowledgeFile).where(KnowledgeFile.record_id == record_id)
    ).all()
    if not links:
        return []
    file_ids = [link.file_id for link in links]
    files = session.exec(select(File).where(File.id.in_(file_ids))).all()
    by_id = {f.id: f for f in files}
    return [
        {"id": fid, "path": by_id[fid].path, "extension": by_id[fid].extension}
        for fid in file_ids
        if fid in by_id
    ]


def knowledge_stats(session: Session) -> dict:
    """Aggregate counts across the knowledge base.

    "Active" means ``status != 'stale'`` (records are written with
    status='done'; there is no literal 'active' value). ``topics`` counts the
    distinct topic strings across all records.
    """
    records = session.exec(select(KnowledgeRecord)).all()
    stale = sum(1 for r in records if r.status == "stale")
    topics: set[str] = set()
    for r in records:
        topics.update(_json_list(r.topics))
    return {
        "records": len(records),
        "active_records": len(records) - stale,
        "stale_records": stale,
        "entities": len(session.exec(select(Entity)).all()),
        "relationships": len(session.exec(select(Relationship)).all()),
        "topics": len(topics),
    }


def list_knowledge_records(
    session: Session, *, limit: int = 50, offset: int = 0
) -> list[dict]:
    """Knowledge records newest-first (processed_at desc, id desc tiebreak)."""
    rows = session.exec(
        select(KnowledgeRecord)
        .order_by(KnowledgeRecord.processed_at.desc(), KnowledgeRecord.id.desc())
        .offset(offset)
        .limit(limit)
    ).all()
    return [
        {
            "knowledge_id": r.knowledge_id,
            "title": r.title,
            "summary": r.summary,
            "topics": _json_list(r.topics),
            "status": r.status,
            "processed_at": r.processed_at,
        }
        for r in rows
    ]


def get_knowledge_record(session: Session, knowledge_id: str) -> dict | None:
    """Full detail for one record (scalar fields + entities/dates/locations + files)."""
    rec = session.exec(
        select(KnowledgeRecord).where(KnowledgeRecord.knowledge_id == knowledge_id)
    ).first()
    if rec is None:
        return None
    entities = [
        {"name": e.get("name"), "type": e.get("type")} for e in _json_list(rec.entities_json)
        if isinstance(e, dict)
    ]
    return {
        "knowledge_id": rec.knowledge_id,
        "title": rec.title,
        "description": rec.description,
        "summary": rec.summary,
        "topics": _json_list(rec.topics),
        "entities": entities,
        "dates": _json_list(rec.dates_json),
        "locations": _json_list(rec.locations_json),
        "model_name": rec.model_name,
        "status": rec.status,
        "processed_at": rec.processed_at,
        "files": _record_files(session, rec.id),
    }


def get_related_files(session: Session, knowledge_id: str) -> list[dict]:
    """Records related via Relationship in EITHER direction, deduped by knowledge_id.

    Each entry: {knowledge_id, title, type (relationship type), confidence,
    files}. Empty when the record is unknown or has no edges.
    """
    rec = session.exec(
        select(KnowledgeRecord).where(KnowledgeRecord.knowledge_id == knowledge_id)
    ).first()
    if rec is None:
        return []

    edges = session.exec(
        select(Relationship).where(
            (Relationship.source_record_id == rec.id)
            | (Relationship.target_record_id == rec.id),
            Relationship.status != "rejected",
        )
    ).all()

    other_ids = [
        e.target_record_id if e.source_record_id == rec.id else e.source_record_id
        for e in edges
    ]
    others = {r.id: r for r in session.exec(select(KnowledgeRecord).where(
        KnowledgeRecord.id.in_(other_ids)
    )).all()} if other_ids else {}

    seen: set[str] = set()
    result: list[dict] = []
    for e in edges:
        other_id = e.target_record_id if e.source_record_id == rec.id else e.source_record_id
        other = others.get(other_id)
        # An edge is active only if its status is not rejected AND the other
        # endpoint's record is not stale (phase-05: refinement rejections and
        # sync_staleness make both occur). Skip otherwise.
        if other is None or other.status == "stale" or other.knowledge_id in seen:
            continue
        seen.add(other.knowledge_id)
        result.append({
            "knowledge_id": other.knowledge_id,
            "title": other.title,
            "type": e.type,
            "confidence": e.confidence,
            "files": _record_files(session, other.id),
        })
    return result


def find_by_entity(session: Session, name: str, *, limit: int = 50) -> list[dict]:
    """Records linked to the canonical Entity whose normalized_name matches.

    Case-insensitive via ``_normalize`` (mirrors entity storage). Each entry:
    {knowledge_id, title, summary}.
    """
    entity = session.exec(
        select(Entity).where(Entity.normalized_name == _normalize(name))
    ).first()
    if entity is None:
        return []

    links = session.exec(
        select(KnowledgeEntity).where(KnowledgeEntity.entity_id == entity.id)
    ).all()
    if not links:
        return []

    records = session.exec(
        select(KnowledgeRecord).where(
            KnowledgeRecord.id.in_([link.record_id for link in links])
        )
    ).all()
    by_id = {r.id: r for r in records}
    return [
        {"knowledge_id": by_id[link.record_id].knowledge_id,
         "title": by_id[link.record_id].title,
         "summary": by_id[link.record_id].summary}
        for link in links[:limit]
        if link.record_id in by_id
    ]


def find_by_topic(session: Session, topic: str, *, limit: int = 50) -> list[dict]:
    """Records whose topics JSON array contains ``topic`` as a WHOLE ELEMENT.

    Uses SQLite json_each with exact equality — NOT LIKE, so "la" does not
    match "launch". Each entry: {knowledge_id, title, summary}.
    """
    rows = session.execute(
        text(
            "SELECT knowledge_id, title, summary FROM knowledge_records "
            "WHERE topics IS NOT NULL AND EXISTS ("
            "SELECT 1 FROM json_each(topics) je WHERE je.value = :t"
            ") LIMIT :lim"
        ),
        {"t": topic, "lim": limit},
    ).all()
    return [
        {"knowledge_id": row[0], "title": row[1], "summary": row[2]} for row in rows
    ]


def traverse_knowledge_graph(
    session: Session, knowledge_id: str, *, depth: int = 1
) -> dict:
    """BFS over Relationship edges (either direction), bounded by ``depth`` hops.

    Returns {"nodes": [{knowledge_id, title}], "edges": [{source, target, type,
    confidence}]}. ``nodes`` always includes the start record when it exists;
    unknown start yields {"nodes": [], "edges": []}.
    """
    rec = session.exec(
        select(KnowledgeRecord).where(KnowledgeRecord.knowledge_id == knowledge_id)
    ).first()
    if rec is None:
        return {"nodes": [], "edges": []}

    # Load all edges once; adjacency is undirected (either direction). Rejected
    # edges are never active, so they are excluded up front.
    edges = [e for e in session.exec(select(Relationship)).all() if e.status != "rejected"]
    adjacency: dict[int, list[Relationship]] = {}
    for e in edges:
        adjacency.setdefault(e.source_record_id, []).append(e)
        adjacency.setdefault(e.target_record_id, []).append(e)

    records = {r.id: r for r in session.exec(select(KnowledgeRecord)).all()}

    visited: set[int] = {rec.id}
    frontier = [rec.id]
    seen_edges: set[int] = set()
    for _ in range(max(depth, 0)):
        next_frontier: list[int] = []
        for node_id in frontier:
            for e in adjacency.get(node_id, ()):  # type: ignore[arg-type]
                if e.id in seen_edges:
                    continue
                other = (
                    e.target_record_id if e.source_record_id == node_id else e.source_record_id
                )
                other_rec = records.get(other)
                # An edge is active only if the other endpoint's record is not
                # stale (phase-05: sync_staleness marks records stale). Skip it.
                if other_rec is not None and other_rec.status == "stale":
                    continue
                seen_edges.add(e.id)
                if other not in visited:
                    visited.add(other)
                    next_frontier.append(other)
        frontier = next_frontier

    return {
        "nodes": [
            {"knowledge_id": records[i].knowledge_id, "title": records[i].title}
            for i in sorted(visited)
            if i in records
        ],
        "edges": [
            {
                "source": records[e.source_record_id].knowledge_id,
                "target": records[e.target_record_id].knowledge_id,
                "type": e.type,
                "confidence": e.confidence,
            }
            for e in edges
            if e.id in seen_edges and e.source_record_id in records and e.target_record_id in records
        ],
    }


def files_for_records(session: Session, record_ids: list[int]) -> dict[int, list[dict]]:
    """Map record_id -> [{id, path, extension}] via KnowledgeFile + File.

    Ids with no files map to [].
    """
    result: dict[int, list[dict]] = {rid: [] for rid in record_ids}
    if not record_ids:
        return result

    links = session.exec(
        select(KnowledgeFile).where(KnowledgeFile.record_id.in_(record_ids))
    ).all()
    file_ids = [link.file_id for link in links]
    files: dict[int, File] = {}
    if file_ids:
        files = {f.id: f for f in session.exec(select(File).where(File.id.in_(file_ids))).all()}

    for link in links:
        f = files.get(link.file_id)
        if f is not None and link.record_id in result:
            result[link.record_id].append(
                {"id": f.id, "path": f.path, "extension": f.extension}
            )
    return result
