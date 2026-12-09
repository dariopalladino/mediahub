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

Entity resolution (phase 03): canonicalize named entities across knowledge
records and link each record to its canonical Entity rows.

The same real-world entity mentioned with different casing or whitespace
("Alice", "alice ", "ALICE") collapses to one Entity keyed by
``normalized_name``; first-seen display name and type win. Records link to
entities via the KnowledgeEntity table, which is what makes the knowledge
graph interconnected.
"""
from __future__ import annotations

from sqlmodel import Session, select

from mediactl.semantic.models import Entity, KnowledgeEntity
from mediactl.semantic.schemas import EntityMention


def normalize_name(name: str) -> str:
    """Canonical key for an entity name: stripped and lowercased."""
    return name.strip().lower()


def _mention_pairs(entities) -> list[tuple[str, str | None]]:
    """Normalize a mention list (dicts or EntityMention objects) to (name, type)."""
    pairs: list[tuple[str, str | None]] = []
    for mention in entities:
        if isinstance(mention, EntityMention):
            pairs.append((mention.name, mention.type))
        else:  # dict from json.loads(entities_json)
            pairs.append((mention.get("name"), mention.get("type")))
    return pairs


def resolve_entities(
    session: Session, record_id: int, entities: list[dict | EntityMention] | None
) -> int:
    """Upsert canonical Entities for a record's mentions and link the record to them.

    ``entities`` may be a list of dicts (as parsed from
    ``KnowledgeRecord.entities_json``) or a list of :class:`EntityMention`.

    Each mention upserts an Entity keyed by ``normalized_name``; if the
    canonical entity already exists its display name and type are left
    untouched (first-seen wins). The record<->entity link is upserted too, so
    repeated calls are idempotent. Commits on success; returns the number of
    DISTINCT canonical entities linked for this record (0 for None/empty input).
    """
    if not entities:
        return 0

    linked_ids: set[int] = set()
    for name, type_ in _mention_pairs(entities):
        normalized = normalize_name(name)

        entity = session.exec(select(Entity).where(Entity.normalized_name == normalized)).first()
        if entity is None:
            entity = Entity(name=name, type=type_, normalized_name=normalized)
            session.add(entity)
            # Sessions in this codebase run with autoflush=False, so flush to
            # assign the id before it is used for the link below.
            session.flush()

        if entity.id not in linked_ids:
            # Not yet handled for this record in this call. The link lookup sees
            # committed state only (autoflush is off), which is correct: each
            # entity id is processed once per call, and prior calls committed.
            link = session.exec(
                select(KnowledgeEntity).where(
                    KnowledgeEntity.record_id == record_id,
                    KnowledgeEntity.entity_id == entity.id,
                )
            ).first()
            if link is None:
                session.add(KnowledgeEntity(record_id=record_id, entity_id=entity.id))

        linked_ids.add(entity.id)

    session.commit()
    return len(linked_ids)
