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

Bounded semantic-search / retrieval primitive for the Semantic Knowledge
Engine (phase 03). Given a query embedding, finds the most similar existing
knowledge records via sqlite-vec KNN over ``vec_knowledge``, scores them with
Python-side cosine similarity (scale-invariant, clamped to [0, 1]), and — for
``retrieve_candidates`` — reports entity/topic overlap against a source record.

``retrieve_candidates`` is the pipeline-facing entry point (the phase-03
stage-6 hook); ``semantic_search`` is the standalone primitive later exposed
as an MCP tool.
"""
from __future__ import annotations

import json
import math
import struct
from dataclasses import dataclass, field

from sqlalchemy import bindparam, text
from sqlmodel import Session, select

from mediactl.semantic.models import (
    KnowledgeRecord,
    VecDimensionMismatch,
    load_vec_extension,
)


@dataclass
class Candidate:
    """A retrieval result: a similar knowledge record plus overlap metadata."""

    record_id: int
    # The candidate record's stable id, e.g. "kn_...".
    knowledge_id: str
    # Cosine similarity, clamped to [0.0, 1.0].
    similarity: float
    shared_entities: list[str] = field(default_factory=list)
    shared_topics: list[str] = field(default_factory=list)


def cosine_similarity(a: list[float], b: list[float]) -> float:
    """Cosine similarity of two vectors, clamped to [0.0, 1.0].

    Returns 0.0 if either vector's norm is zero (undefined direction).
    """
    dot = sum(x * y for x, y in zip(a, b, strict=True))
    norm_a = math.sqrt(sum(x * x for x in a))
    norm_b = math.sqrt(sum(y * y for y in b))
    if norm_a == 0.0 or norm_b == 0.0:
        return 0.0
    return max(0.0, min(1.0, dot / (norm_a * norm_b)))


def _entity_names(entities_json: str | None) -> list[str]:
    """Entity names from a record's entities_json snapshot (order preserved)."""
    if not entities_json:
        return []
    try:
        data = json.loads(entities_json)
    except (json.JSONDecodeError, TypeError):
        return []
    if not isinstance(data, list):
        return []
    return [item["name"] for item in data if isinstance(item, dict) and isinstance(item.get("name"), str)]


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


def _embedding_dim(blob: object) -> int:
    """Dimension of one stored embedding (float32 LE BLOB, or JSON list)."""
    if isinstance(blob, (bytes, bytearray)):
        return len(blob) // 4
    try:
        data = json.loads(blob)  # type: ignore[arg-type]
    except (json.JSONDecodeError, TypeError):
        raise VecDimensionMismatch("could not determine vec_knowledge embedding dimension") from None
    if isinstance(data, list):
        return len(data)
    raise VecDimensionMismatch("could not determine vec_knowledge embedding dimension")


def _knn_rowids(session: Session, vector: list[float]) -> list[int]:
    """Rowids of all vec_knowledge rows via a KNN query with k = table size.

    Cosine is computed in Python (scale-invariant), so the KNN distance order
    only bounds the candidate set: k covers every row and callers re-sort by
    cosine. Raises VecDimensionMismatch if the query vector's length differs
    from a stored embedding's dimension (an empty table accepts any non-empty
    query).
    """
    load_vec_extension(session.connection().connection.dbapi_connection)

    count = session.execute(text("SELECT COUNT(*) FROM vec_knowledge")).scalar() or 0
    if count == 0:
        return []

    sample = session.execute(text("SELECT embedding FROM vec_knowledge LIMIT 1")).fetchone()
    dim = _embedding_dim(sample[0]) if sample is not None else len(vector)
    if dim != len(vector):
        raise VecDimensionMismatch(
            f"query vector has dimension {len(vector)}, but vec_knowledge "
            f"stores embeddings of dimension {dim}"
        )

    blob = struct.pack(f"<{len(vector)}f", *vector)
    rows = session.execute(
        text(
            "SELECT rowid, distance FROM vec_knowledge "
            "WHERE embedding MATCH :q AND k = :k ORDER BY distance"
        ),
        {"q": blob, "k": count},
    ).fetchall()
    return [int(r[0]) for r in rows]


def _embeddings_for(session: Session, rowids: list[int]) -> dict[int, list[float]]:
    """Stored embeddings for the given rowids, unpacked to float lists."""
    if not rowids:
        return {}
    stmt = text("SELECT rowid, embedding FROM vec_knowledge WHERE rowid IN :ids").bindparams(
        bindparam("ids", expanding=True)
    )
    out: dict[int, list[float]] = {}
    for rid, blob in session.execute(stmt, {"ids": rowids}).fetchall():
        if isinstance(blob, (bytes, bytearray)):
            out[int(rid)] = list(struct.unpack(f"<{len(blob) // 4}f", blob))
        else:
            try:
                data = json.loads(blob)  # type: ignore[arg-type]
                if isinstance(data, list):
                    out[int(rid)] = [float(x) for x in data]
            except (json.JSONDecodeError, TypeError, ValueError):
                continue
    return out


def _records_for(session: Session, rowids: list[int]) -> dict[int, KnowledgeRecord]:
    if not rowids:
        return {}
    rows = session.exec(select(KnowledgeRecord).where(KnowledgeRecord.id.in_(rowids))).all()
    return {r.id: r for r in rows if r.id is not None}


def _overlap(
    source: KnowledgeRecord | None, rec: KnowledgeRecord
) -> tuple[list[str], list[str]]:
    """(shared_entities, shared_topics) of ``rec`` against the source record.

    Entity names match case-insensitively and are reported in the source
    record's casing; topics match exactly. Both lists keep first-seen order
    and contain no duplicates.
    """
    if source is None:
        return [], []

    src_names = {n.lower(): n for n in _entity_names(source.entities_json)}
    shared_entities: list[str] = []
    for name in _entity_names(rec.entities_json):
        key = name.lower()
        if key in src_names and key not in {s.lower() for s in shared_entities}:
            shared_entities.append(src_names[key])

    cand_topics = set(_topic_list(rec.topics))
    shared_topics: list[str] = []
    for topic in _topic_list(source.topics):
        if topic in cand_topics and topic not in shared_topics:
            shared_topics.append(topic)

    return shared_entities, shared_topics


def embedding_for(session: Session, record_id: int) -> list[float] | None:
    """The stored embedding for one knowledge record, or None if absent.

    Public helper over :func:`_embeddings_for` for callers that need a single
    record's vector (e.g. the phase-05 clustering sweep). Returns None when the
    record has no vec_knowledge row.
    """
    return _embeddings_for(session, [record_id]).get(record_id)


def retrieve_candidates(
    session: Session,
    record_id: int,
    vector: list[float],
    top_k: int = 10,
    similarity_threshold: float = 0.5,
) -> list[Candidate]:
    """Bounded KNN retrieval of the records most similar to ``vector``.

    Excludes the source record (a record is never its own candidate) and stale
    records, scores each candidate by Python-side cosine similarity (clamped to
    [0, 1]), drops candidates below ``similarity_threshold``, and reports
    entity/topic overlap against the source record. Returns at most ``top_k``
    candidates sorted by similarity descending.
    """
    rowids = _knn_rowids(session, vector)
    if not rowids:
        return []

    embeddings = _embeddings_for(session, rowids)
    records = _records_for(session, rowids)
    source = session.get(KnowledgeRecord, record_id)

    candidates: list[Candidate] = []
    for rid in rowids:
        if rid == record_id:
            continue
        rec = records.get(rid)
        if rec is None or rec.status == "stale":
            continue
        emb = embeddings.get(rid)
        if emb is None:
            continue
        sim = cosine_similarity(vector, emb)
        if sim < similarity_threshold:
            continue
        shared_entities, shared_topics = _overlap(source, rec)
        candidates.append(
            Candidate(
                record_id=rid,
                knowledge_id=rec.knowledge_id,
                similarity=sim,
                shared_entities=shared_entities,
                shared_topics=shared_topics,
            )
        )

    candidates.sort(key=lambda c: c.similarity, reverse=True)
    return candidates[:top_k]


def semantic_search(session: Session, vector: list[float], top_k: int = 10) -> list[Candidate]:
    """Standalone KNN retrieval with no source record.

    Same bounded retrieval as :func:`retrieve_candidates` but without a source:
    no self-exclusion and no overlap (both shared lists empty). This is the
    primitive later exposed as an MCP tool. Returns at most ``top_k`` candidates
    sorted by similarity descending.
    """
    rowids = _knn_rowids(session, vector)
    if not rowids:
        return []

    embeddings = _embeddings_for(session, rowids)
    records = _records_for(session, rowids)

    candidates: list[Candidate] = []
    for rid in rowids:
        rec = records.get(rid)
        if rec is None:  # orphan vec row without a record — skip
            continue
        emb = embeddings.get(rid)
        if emb is None:
            continue
        candidates.append(
            Candidate(
                record_id=rid,
                knowledge_id=rec.knowledge_id,
                similarity=cosine_similarity(vector, emb),
            )
        )

    candidates.sort(key=lambda c: c.similarity, reverse=True)
    return candidates[:top_k]
