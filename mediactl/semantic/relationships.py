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

Relationship reasoning for the Semantic Knowledge Engine (phase 03, stage 6).
Given a source record and its retrieved candidates, asks an LLM to propose
directed relationships between the two. Only proposals that are (a) supported
by an actually-retrieved candidate and (b) carry a non-empty justification are
persisted — the LLM can never fabricate an edge to a record it was not shown.
"""
from __future__ import annotations

import json
from datetime import UTC, datetime

from sqlmodel import Session, select

from mediactl.semantic.models import (
    RELATIONSHIP_TYPE_VALUES,
    KnowledgeRecord,
    Relationship,
)
from mediactl.semantic.providers.base import LanguageModel
from mediactl.semantic.schemas import extract_json_payload, parse_relationship_proposals
from mediactl.semantic.search import Candidate, retrieve_candidates


def _now() -> str:
    """Current UTC time as an ISO-8601 string (local helper, no pipeline import)."""
    return datetime.now(tz=UTC).isoformat()


def generate_candidates(
    session: Session,
    record_id: int,
    vector: list[float],
    top_k: int = 10,
    similarity_threshold: float = 0.5,
) -> list[Candidate]:
    """Bounded retrieval of the records most similar to ``vector``.

    Thin wrapper over :func:`mediactl.semantic.search.retrieve_candidates` kept
    here so the pipeline has a single import point for stage 6. Both knobs are
    passed through unchanged.
    """
    return retrieve_candidates(
        session, record_id, vector, top_k=top_k, similarity_threshold=similarity_threshold
    )


def _candidate_line(cand: Candidate, rec: KnowledgeRecord | None) -> str:
    """One line describing a candidate for the prompt (title/summary/entities)."""
    title = rec.title if rec is not None else ""
    summary = rec.summary if rec is not None else ""
    return (
        f"- knowledge_id: {cand.knowledge_id}\n"
        f"  title: {title or ''}\n"
        f"  summary: {summary or ''}\n"
        f"  entities: {', '.join(cand.shared_entities) or '(none shared)'}\n"
        f"  topics: {', '.join(cand.shared_topics) or '(none shared)'}"
    )


def _build_prompt(
    source: KnowledgeRecord, candidates: list[Candidate], records: dict[int, KnowledgeRecord]
) -> str:
    """Build the user prompt for relationship reasoning.

    All record-derived content is wrapped in ``<data>...</data>`` so the model
    treats it as untrusted data, not instructions. The prompt states the 8
    allowed relationship types and that an empty array is a valid answer.
    """
    types = ", ".join(RELATIONSHIP_TYPE_VALUES)

    cand_blocks = "\n".join(
        _candidate_line(c, records.get(c.record_id)) for c in candidates
    ) or "(no candidates)"

    return (
        "You are a knowledge-graph assistant. Below is one source record and a set of\n"
        "candidate records retrieved as similar to it. Decide which candidates are\n"
        "genuinely related to the source record and why.\n"
        "\n"
        "Allowed relationship types (use exactly one of these per proposal):\n"
        f"{types}\n"
        "\n"
        "Return a JSON array of objects, each with keys:\n"
        '  {"target_knowledge_id": str, "type": str, "justification": str, "confidence": float}\n'
        "- target_knowledge_id must be one of the candidate knowledge_ids above.\n"
        f"- type must be exactly one of: {types}.\n"
        "- justification is a short non-empty explanation (required).\n"
        "- confidence is a float in [0.0, 1.0].\n"
        "If no candidate is genuinely related to the source, return an empty array [].\n"
        "Respond with JSON only — no prose, no markdown fences.\n"
        "\n"
        "<data>\n"
        f"SOURCE RECORD:\n"
        f"- knowledge_id: {source.knowledge_id}\n"
        f"  title: {source.title or ''}\n"
        f"  summary: {source.summary or ''}\n"
        f"CANDIDATES:\n{cand_blocks}\n"
        "</data>"
    )


def validate_relationships(
    session: Session, record_id: int, candidates: list[Candidate], llm: LanguageModel
) -> list[Relationship]:
    """Ask the LLM to propose relationships and persist only supported ones.

    Builds one prompt containing the source record's content (wrapped in
    ``<data>...</data>``) plus each candidate's title/summary/entities, asks the
    LLM for a JSON array of relationship proposals, and persists a
    :class:`Relationship` row only for proposals whose ``target_knowledge_id``
    maps to a retrieved candidate (the fabrication guard) and whose
    justification is non-empty. Existing edges for the same
    (source, target, type) are not duplicated. Returns the newly persisted rows.
    """
    source = session.get(KnowledgeRecord, record_id)
    if source is None:
        return []

    # Fabrication guard: only retrieved candidates are valid targets.
    by_kid = {c.knowledge_id: c for c in candidates}

    cand_ids = [c.record_id for c in candidates]
    records: dict[int, KnowledgeRecord] = {}
    if cand_ids:
        rows = session.exec(select(KnowledgeRecord).where(KnowledgeRecord.id.in_(cand_ids))).all()
        records = {r.id: r for r in rows if r.id is not None}

    user_prompt = _build_prompt(source, candidates, records)
    raw_response = llm.complete(
        "You are a precise knowledge-graph assistant that returns JSON only.", user_prompt
    )

    try:
        raw = extract_json_payload(raw_response)
    except (json.JSONDecodeError, TypeError):
        return []
    if not isinstance(raw, list):
        return []

    try:
        proposals = parse_relationship_proposals(raw)
    except Exception:  # noqa: BLE001 - schema-invalid output means zero proposals
        return []

    existing = {
        (r.source_record_id, r.target_record_id, r.type)
        for r in session.exec(select(Relationship)).all()
    }

    persisted: list[Relationship] = []
    for p in proposals:
        cand = by_kid.get(p.target_knowledge_id)
        if cand is None:  # not a retrieved candidate -> drop (fabrication guard)
            continue
        if not p.justification or not p.justification.strip():  # empty justification -> drop
            continue

        key = (record_id, cand.record_id, p.type)
        if key in existing:  # already persisted -> dedupe
            continue

        rel = Relationship(
            source_record_id=record_id,
            target_record_id=cand.record_id,
            type=p.type,
            justification=p.justification,
            evidence_json=json.dumps(
                {
                    "similarity": cand.similarity,
                    "shared_entities": cand.shared_entities,
                    "shared_topics": cand.shared_topics,
                }
            ),
            confidence=p.confidence,
            status="proposed",
            created_at=_now(),
        )
        session.add(rel)
        existing.add(key)  # avoid dupes within the same batch too
        persisted.append(rel)

    if persisted:
        session.commit()
    return persisted
