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

Relationship refinement for the Semantic Knowledge Engine (phase 05, task 3):
a bounded collection-level sweep that takes proposed relationship edges and has
an LLM confirm or reject each one, storing the decision in the edge's evidence.
Only edges with status "proposed" are ever touched, so a second sweep over the
same graph is a no-op. Edges whose endpoint record is missing or stale are
skipped. Schema-invalid LLM output leaves the edge proposed and the sweep
continues — it never raises. DB-only writes: no files are touched and no
commands run.
"""
from __future__ import annotations

import json
from typing import Literal

import structlog
from pydantic import BaseModel, Field
from sqlmodel import Session, select

from mediactl.semantic.models import KnowledgeRecord, Relationship
from mediactl.semantic.providers import Providers

log = structlog.get_logger(__name__)

# At most this many proposed edges are refined per sweep — the boundedness
# guarantee. Oversized work is left for a later sweep, never expanded here.
MAX_REFINE_PER_SWEEP = 50


class RefinementDecision(BaseModel):
    """The LLM's verdict on one proposed relationship edge."""

    decision: Literal["confirm", "reject"]
    reason: str = Field(min_length=1)


def _record_block(rec: KnowledgeRecord) -> str:
    """One record's title/summary/topics/entities for the prompt."""
    return (
        f"- knowledge_id: {rec.knowledge_id}\n"
        f"  title: {rec.title or ''}\n"
        f"  summary: {rec.summary or ''}\n"
        f"  topics: {rec.topics or '[]'}\n"
        f"  entities: {rec.entities_json or '[]'}"
    )


def _build_prompt(
    edge: Relationship, source: KnowledgeRecord, target: KnowledgeRecord
) -> str:
    """Build the user prompt for one edge's refinement.

    Both records' content and the edge's type/justification are wrapped in
    ``<data>...</data>`` so the model treats them as untrusted data, not
    instructions. The prompt asks for a single JSON object with the decision
    and a non-empty reason.
    """
    return (
        "You are a relationship refinement assistant. Below is one proposed\n"
        "relationship edge between two knowledge records, with both records' content.\n"
        "Decide whether the relationship is genuinely supported by the two records.\n"
        "\n"
        "Return a JSON object with keys:\n"
        '  {"decision": "confirm" | "reject", "reason": string}\n'
        "- decision must be exactly \"confirm\" or \"reject\".\n"
        "- reason is a short non-empty explanation (required).\n"
        "Respond with JSON only — no prose, no markdown fences.\n"
        "\n"
        "<data>\n"
        f"EDGE:\n"
        f"- type: {edge.type}\n"
        f"- justification: {edge.justification}\n"
        f"SOURCE RECORD:\n{_record_block(source)}\n"
        f"TARGET RECORD:\n{_record_block(target)}\n"
        "</data>"
    )


def _parse_evidence(raw: str | None) -> dict:
    """The edge's existing evidence as a dict; {} on malformed or absent JSON."""
    if not raw:
        return {}
    try:
        data = json.loads(raw)
    except (json.JSONDecodeError, TypeError):
        return {}
    if not isinstance(data, dict):
        return {}
    return data


def refine_relationships(session: Session, providers: Providers) -> dict[str, int]:
    """Bounded sweep confirming or rejecting proposed relationship edges.

    Selects Relationship rows with status "proposed" ordered by id, limited to
    :data:`MAX_REFINE_PER_SWEEP`. For each edge it loads both endpoint records
    (skipping the edge if either is missing or stale), asks the LLM to confirm
    or reject it, and on a valid decision sets the edge's status and merges
    ``{"refinement": {"decision", "reason"}}`` into the edge's existing
    evidence_json (preserving original keys). Schema-invalid LLM output leaves
    the edge proposed and the sweep continues. Commits once; returns
    ``{"confirmed": int, "rejected": int}``.
    """
    edges = (
        session.exec(
            select(Relationship)
            .where(Relationship.status == "proposed")
            .order_by(Relationship.id)
        )
        .all()[:MAX_REFINE_PER_SWEEP]
    )

    confirmed = 0
    rejected = 0

    for edge in edges:
        source = session.get(KnowledgeRecord, edge.source_record_id)
        target = session.get(KnowledgeRecord, edge.target_record_id)
        if source is None or target is None:
            log.warning(
                "refinement_missing_endpoint",
                edge_id=edge.id,
                source_record_id=edge.source_record_id,
                target_record_id=edge.target_record_id,
            )
            continue
        if source.status == "stale" or target.status == "stale":
            log.info(
                "refinement_skipped_stale",
                edge_id=edge.id,
                source_record_id=edge.source_record_id,
                target_record_id=edge.target_record_id,
            )
            continue

        user_prompt = _build_prompt(edge, source, target)

        try:
            raw_response = providers.llm.complete(
                "You are a precise relationship refinement assistant that returns JSON only.",
                user_prompt,
            )
        except Exception as exc:  # noqa: BLE001 - per-item LLM failure means skip
            log.warning(
                "refinement_llm_failed", edge_id=edge.id, error=str(exc)
            )
            continue

        try:
            decision = RefinementDecision.model_validate_json(raw_response)
        except Exception as exc:  # noqa: BLE001 - schema-invalid output means skip
            log.warning(
                "refinement_invalid_response", edge_id=edge.id, error=str(exc)
            )
            continue

        evidence = _parse_evidence(edge.evidence_json)
        evidence["refinement"] = {"decision": decision.decision, "reason": decision.reason}
        edge.evidence_json = json.dumps(evidence)

        if decision.decision == "confirm":
            edge.status = "confirmed"
            confirmed += 1
        else:
            edge.status = "rejected"
            rejected += 1

    if confirmed or rejected:
        session.commit()

    return {"confirmed": confirmed, "rejected": rejected}
