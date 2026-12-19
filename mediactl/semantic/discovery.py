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

Concept / event discovery for the Semantic Knowledge Engine (phase 03, task 5):
a bounded collection-level sweep that finds cross-record associations the
per-asset pass may have missed. Non-stale records are grouped by (a) shared
event-type Entity and (b) shared (date, location) pairs; each small group is
run through relationship validation. Groups larger than the bound are skipped
with a warning — this is the "no exhaustive pairwise" guarantee at the
collection level. DB-only writes: no files are touched and no commands run.
"""
from __future__ import annotations

import json

import structlog
from sqlmodel import Session, select

from mediactl.semantic.models import Entity, KnowledgeEntity, KnowledgeRecord
from mediactl.semantic.providers import Providers
from mediactl.semantic.relationships import validate_relationships
from mediactl.semantic.search import Candidate

log = structlog.get_logger()

# Groups larger than this are skipped (with a warning) rather than expanded
# into O(n^2) pairwise validation — the collection-level boundedness guarantee.
MAX_GROUP_SIZE = 8

# Discovery is grouping-based, not vector-based: candidates come from group
# membership, so there is no real similarity score. 1.0 is a documented
# placeholder — it only lands in Relationship.evidence_json (provenance), never
# gates persistence, so the value is safe.
PLACEHOLDER_SIMILARITY = 1.0


def _string_list(raw: str | None) -> list[str]:
    """Strings from a record's JSON-list field (dates/locations), else []."""
    if not raw:
        return []
    try:
        data = json.loads(raw)
    except (json.JSONDecodeError, TypeError):
        return []
    if not isinstance(data, list):
        return []
    return [item for item in data if isinstance(item, str)]


def _build_groups(
    session: Session, records: dict[int, KnowledgeRecord]
) -> list[tuple[str, frozenset[int], str | None]]:
    """Group non-stale records by shared event entity and (date, location).

    Returns a list of ``(key, member_ids, shared_event_name)`` where
    ``shared_event_name`` is the event entity's name for mechanism (a) groups
    and None for mechanism (b). Keys are unique per group.
    """
    groups: dict[str, tuple[frozenset[int], str | None]] = {}

    # (a) shared event-type Entity: same normalized_name, type == "event".
    for ent in session.exec(select(Entity).where(Entity.type == "event")).all():
        if ent.id is None:
            continue
        links = session.exec(
            select(KnowledgeEntity).where(KnowledgeEntity.entity_id == ent.id)
        ).all()
        members = frozenset(link.record_id for link in links if link.record_id in records)
        if len(members) < 2:
            continue
        key = f"event:{ent.normalized_name}"
        groups[key] = (members, ent.name)

    # (b) shared (date, location) pairs from the record's JSON snapshots.
    for rec in records.values():
        if rec.id is None:
            continue
        for date in _string_list(rec.dates_json):
            for location in _string_list(rec.locations_json):
                key = f"dl:{date}:{location}"
                members, _name = groups.get(key, (frozenset(), None))
                groups[key] = (members | {rec.id}, _name)

    return [(key, members, name) for key, (members, name) in groups.items()]


def discover_relationships(session: Session, providers: Providers) -> int:
    """Bounded collection-level sweep creating cross-record relationships.

    Groups non-stale records by shared event-type entity and shared
    (date, location) pairs; processes only groups of size 2..8 (larger groups
    are skipped with a structlog warning); and runs :func:`validate_relationships`
    on each member against the other members of its group. A record pair is
    validated at most once per sweep (groups are deduped by pair). Returns the
    total number of newly-persisted Relationship rows (validate_relationships
    dedupes against existing DB rows, so its return value is exactly the new
    rows).
    """
    records = {
        r.id: r
        for r in session.exec(select(KnowledgeRecord)).all()
        if r.id is not None and r.status != "stale"
    }

    groups = _build_groups(session, records)
    # Deterministic processing order.
    groups.sort(key=lambda g: g[0])

    seen_pairs: set[frozenset[int]] = set()
    created = 0

    for key, members, shared_event_name in groups:
        if len(members) > MAX_GROUP_SIZE:
            log.warning(
                "discovery_group_too_large", group=key, size=len(members), max=MAX_GROUP_SIZE
            )
            continue

        member_ids = sorted(members)
        # Pairs of this group not yet validated by an earlier (overlapping) group.
        new_pairs = [
            frozenset({a, b})
            for i, a in enumerate(member_ids)
            for b in member_ids[i + 1 :]
            if frozenset({a, b}) not in seen_pairs
        ]
        if not new_pairs:  # every pair already covered -> nothing to validate
            continue
        seen_pairs.update(new_pairs)

        for rec_id in member_ids:
            candidates = [
                Candidate(
                    record_id=other,
                    knowledge_id=records[other].knowledge_id,
                    similarity=PLACEHOLDER_SIMILARITY,  # grouping-based, not vector-based
                    shared_entities=[shared_event_name] if shared_event_name else [],
                )
                for other in member_ids
                if other != rec_id and frozenset({rec_id, other}) in new_pairs
            ]
            if not candidates:  # all of this member's pairs were already seen
                continue
            created += len(validate_relationships(session, rec_id, candidates, providers.llm))

    return created
