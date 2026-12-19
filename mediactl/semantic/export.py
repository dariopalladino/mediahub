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

Obsidian export surface for the semantic knowledge base (phase 04, task 5).

A read-only projection of the authoritative SQLite knowledge base into
Markdown notes. The export writes DERIVED artifacts under a dedicated
``mediahub-knowledge/`` subfolder of the output root and never touches the
database. It applies a diff-not-clobber rule: an existing note whose content
differs from what we would write is left as-is (counted ``user_edited``) so a
user's edits to a derived note are never destroyed. Orphaned files (notes that
no longer map to any active record) are counted but never deleted.

Layout under ``output_dir / "mediahub-knowledge"``:
  - ``notes/<knowledge_id>.md``   one note per active record
  - ``topics/<topic-slug>.md``    a MOC (map of content) per distinct topic
  - ``entities/<entity-slug>.md`` a MOC per canonical entity

Wikilinks use the knowledge_id as the note filename stem, so ``[[kn_abc...]]``
resolves to a real note in Obsidian.
"""
from __future__ import annotations

import json
import re
from pathlib import Path

import yaml
from sqlmodel import Session, select

from mediactl.semantic.models import (
    Entity,
    KnowledgeEntity,
    KnowledgeRecord,
    Relationship,
)

# The dedicated subfolder the export owns. Nothing is ever written outside it.
SUBFOLDER = "mediahub-knowledge"


def _slug(name: str) -> str:
    """Filename slug for a topic/entity.

    Lowercase, replace runs of non-alphanumerics with ``-``, strip leading and
    trailing ``-``. Empty input yields an empty string (caller guards against it).
    """
    return re.sub(r"[^a-z0-9]+", "-", name.lower()).strip("-")


def _json_list(raw: str | None) -> list[str]:
    """Parse a JSON-encoded list column; None/empty/malformed yields []."""
    if not raw:
        return []
    try:
        value = json.loads(raw)
    except (TypeError, ValueError):
        return []
    return value if isinstance(value, list) else []


def _record_files(session: Session, record_ids: list[int]) -> dict[int, list[str]]:
    """Map record_id -> [original file path] via KnowledgeFile + File."""
    from mediactl.db.models import File
    from mediactl.semantic.models import KnowledgeFile

    result: dict[int, list[str]] = {rid: [] for rid in record_ids}
    if not record_ids:
        return result

    links = session.exec(
        select(KnowledgeFile).where(KnowledgeFile.record_id.in_(record_ids))
    ).all()
    file_ids = [link.file_id for link in links]
    files: dict[int, str] = {}
    if file_ids:
        files = {f.id: f.path for f in session.exec(
            select(File).where(File.id.in_(file_ids))
        ).all()}

    for link in links:
        path = files.get(link.file_id)
        if path is not None and link.record_id in result:
            result[link.record_id].append(path)
    return result


def _related_ids(session: Session, record_id: int) -> list[str]:
    """knowledge_ids of records related to ``record_id`` via Relationship, either
    direction, deduped and ordered by knowledge_id."""
    edges = session.exec(
        select(Relationship).where(
            (Relationship.source_record_id == record_id)
            | (Relationship.target_record_id == record_id),
            Relationship.status != "rejected",
        )
    ).all()
    other_ids = [
        e.target_record_id if e.source_record_id == record_id else e.source_record_id
        for e in edges
    ]
    if not other_ids:
        return []
    others = session.exec(
        select(KnowledgeRecord).where(KnowledgeRecord.id.in_(other_ids))
    ).all()
    seen: set[str] = set()
    result: list[str] = []
    for r in others:
        # An edge is active only if the other endpoint's record is not stale
        # (phase-05: sync_staleness marks records stale). Skip otherwise.
        if r.status == "stale" or r.knowledge_id in seen:
            continue
        seen.add(r.knowledge_id)
        result.append(r.knowledge_id)
    return sorted(result)


def _note_content(
    rec: KnowledgeRecord, files: list[str], related: list[str]
) -> str:
    """Render one record note: YAML frontmatter + summary + Files + Related."""
    fm = yaml.safe_dump(
        {
            "knowledge_id": rec.knowledge_id,
            "title": rec.title,
            "status": rec.status,
            "processed_at": rec.processed_at,
        },
        sort_keys=False,
    ).rstrip("\n")

    lines: list[str] = ["---", fm, "---", ""]
    if rec.summary:
        lines += [f"# {rec.title or rec.knowledge_id}", "", rec.summary, ""]
    else:
        lines += [f"# {rec.title or rec.knowledge_id}", ""]

    lines.append("## Files")
    if files:
        lines += [f"- {p}" for p in files]
    else:
        lines.append("- (none)")
    lines.append("")

    lines.append("## Related")
    if related:
        lines += [f"- [[{kid}]]" for kid in related]
    else:
        lines.append("- (none)")
    lines.append("")

    return "\n".join(lines)


def _moc_content(title: str, records: list[KnowledgeRecord]) -> str:
    """Render a MOC (map of content) note listing the records it covers."""
    lines: list[str] = [f"# {title}", ""]
    if records:
        lines += [f"- [[{r.knowledge_id}]] — {r.title or r.knowledge_id}" for r in records]
    else:
        lines.append("- (none)")
    lines.append("")
    return "\n".join(lines)


def export_vault(session: Session, output_dir: Path, *, dry_run: bool = False) -> dict:
    """Project the knowledge base into Markdown notes under ``output_dir``.

    Writes only inside ``output_dir / "mediahub-knowledge"`` and never modifies
    the database. Applies diff-not-clobber per target path:

      - missing            -> write, count ``written``
      - exists, identical  -> no-op, count ``unchanged``
      - exists, differs    -> leave as-is, count ``user_edited``

    Files in the subfolder that no longer map to any active record are counted
    ``orphaned`` but never deleted. With ``dry_run=True`` all counts are computed
    without writing anything.

    Returns ``{"written", "unchanged", "user_edited", "orphaned", "dry_run"}``.
    """
    sub = Path(output_dir) / SUBFOLDER

    # --- Build the full set of target paths + intended content, in memory. ---
    records = session.exec(select(KnowledgeRecord)).all()
    active = [r for r in records if r.status != "stale"]

    files_by_record = _record_files(session, [r.id for r in active])  # type: ignore[arg-type]

    targets: dict[str, str] = {}  # relative path (posix) -> intended content

    for rec in active:
        related = _related_ids(session, rec.id)  # type: ignore[arg-type]
        content = _note_content(rec, files_by_record.get(rec.id, []), related)  # type: ignore[arg-type]
        targets[f"notes/{rec.knowledge_id}.md"] = content

    # Topic MOCs: one per distinct topic across active records.
    topics: dict[str, list[KnowledgeRecord]] = {}  # topic string -> records
    for rec in active:
        for t in _json_list(rec.topics):
            if isinstance(t, str) and t:
                topics.setdefault(t, []).append(rec)
    for topic in sorted(topics):
        slug = _slug(topic)
        if not slug:
            continue
        targets[f"topics/{slug}.md"] = _moc_content(topic, topics[topic])

    # Entity MOCs: one per canonical entity linked to at least one active record.
    active_ids = {r.id for r in active}  # type: ignore[union-attr]
    links = session.exec(select(KnowledgeEntity)).all()
    entity_ids = {link.entity_id for link in links if link.record_id in active_ids}
    entities: dict[int, Entity] = {}
    if entity_ids:
        entities = {e.id: e for e in session.exec(
            select(Entity).where(Entity.id.in_(entity_ids))
        ).all()}

    records_by_entity: dict[int, list[KnowledgeRecord]] = {}
    by_id = {r.id: r for r in active}  # type: ignore[union-attr]
    for link in links:
        if link.record_id in active_ids and link.entity_id in entities:
            records_by_entity.setdefault(link.entity_id, []).append(by_id[link.record_id])  # type: ignore[index]
    for eid in sorted(records_by_entity):
        ent = entities[eid]
        slug = _slug(ent.name) or _slug(ent.normalized_name)
        if not slug:
            continue
        targets[f"entities/{slug}.md"] = _moc_content(ent.name, records_by_entity[eid])

    # --- Apply the diff-not-clobber rule per target path. ---
    written = unchanged = user_edited = 0
    for rel, content in targets.items():
        path = sub / rel
        if not dry_run:
            path.parent.mkdir(parents=True, exist_ok=True)
        if path.exists():
            existing = path.read_text(encoding="utf-8")
            if existing == content:
                unchanged += 1
            else:
                user_edited += 1  # do NOT overwrite a user-edited note
        else:
            written += 1
            if not dry_run:
                path.write_text(content, encoding="utf-8")

    # --- Count orphaned files (never deleted). ---
    orphaned = 0
    if sub.exists():
        for md in sub.rglob("*.md"):
            rel = md.relative_to(sub).as_posix()
            if rel not in targets:
                orphaned += 1

    return {
        "written": written,
        "unchanged": unchanged,
        "user_edited": user_edited,
        "orphaned": orphaned,
        "dry_run": dry_run,
    }
