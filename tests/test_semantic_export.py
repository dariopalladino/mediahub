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

Tests for the phase-04 Obsidian export surface (task 5): a read-only
projection of the knowledge base into Markdown notes, written with a
diff-not-clobber rule so user-edited notes are never overwritten.

Seeding mirrors tests/test_semantic_query.py (init_db + get_session). The
``db`` fixture seeds 2 related records (A->B), a shared entity "Alice",
topics project/launch, and linked File rows. The ``vault`` fixture is a fresh
empty output root; the export writes under vault/mediahub-knowledge.
"""
from __future__ import annotations

import json
from pathlib import Path

import pytest
from sqlmodel import Session

from mediactl.db.models import File
from mediactl.db.session import get_session, init_db
from mediactl.semantic.models import (
    Entity,
    KnowledgeEntity,
    KnowledgeFile,
    KnowledgeRecord,
    Relationship,
)

DIM = 8


def _add_file(session: Session, path: str) -> int:
    """Insert a File row and return its id (captured before the session closes)."""
    f = File(
        path=path,
        filename=Path(path).name,
        extension=Path(path).suffix.lstrip("."),
        size_bytes=100,
        sha256=None,
        md5=None,
        first_seen_at="2020-01-01T00:00:00+00:00",
        last_seen_at="2020-01-01T00:00:00+00:00",
        indexed_at="2020-01-01T00:00:00+00:00",
        created_at="2020-01-01T00:00:00+00:00",
        scan_status="indexed",
    )
    session.add(f)
    session.commit()
    session.refresh(f)
    return f.id


def _add_record(
    session: Session,
    knowledge_id: str,
    sha256: str,
    *,
    title: str,
    summary: str,
    topics: list[str] | None,
    entities_json: str | None,
    processed_at: str,
    status: str = "done",
) -> int:
    """Insert a KnowledgeRecord and return its id."""
    rec = KnowledgeRecord(
        knowledge_id=knowledge_id,
        sha256=sha256,
        title=title,
        description=None,
        summary=summary,
        topics=json.dumps(topics) if topics is not None else None,
        entities_json=entities_json,
        dates_json=None,
        locations_json=None,
        model_name="fake",
        processor_version=None,
        status=status,
        processed_at=processed_at,
    )
    session.add(rec)
    session.commit()
    session.refresh(rec)
    return rec.id


def _seed(session: Session) -> None:
    """Seed 2 records (A->B related), a shared entity Alice, topics project/launch."""
    a = _add_record(
        session, "kn_aaa", "a" * 64,
        title="Record A", summary="About Alice and the project.",
        topics=["project"],
        entities_json=json.dumps([{"name": "Alice", "type": "person"}]),
        processed_at="2026-01-01T00:00:00+00:00",
    )
    b = _add_record(
        session, "kn_bbb", "b" * 64,
        title="Record B", summary="About the launch.",
        topics=["launch"],
        entities_json=json.dumps([{"name": "Alice", "type": "person"}]),
        processed_at="2026-01-02T00:00:00+00:00",
    )

    ent = Entity(name="Alice", type="person", normalized_name="alice")
    session.add(ent)
    session.commit()
    session.refresh(ent)
    session.add(KnowledgeEntity(record_id=a, entity_id=ent.id))
    session.add(KnowledgeEntity(record_id=b, entity_id=ent.id))

    session.add(
        Relationship(
            source_record_id=a, target_record_id=b, type="same_topic",
            justification="Shared topic.", confidence=0.8, status="confirmed",
            created_at="2026-01-03T00:00:00+00:00",
        )
    )

    fa = _add_file(session, "/tmp/a.txt")
    fb = _add_file(session, "/tmp/b.txt")
    session.add(KnowledgeFile(file_id=fa, record_id=a))
    session.add(KnowledgeFile(file_id=fb, record_id=b))
    session.commit()


@pytest.fixture
def db(tmp_path: Path):
    """Fresh temp DB per test, seeded with the 2-record fixture graph."""
    init_db(tmp_path / "test.db", embedding_dimension=DIM)
    with get_session() as session:
        _seed(session)


@pytest.fixture
def vault(tmp_path: Path) -> Path:
    """Fresh empty vault root; the export writes under vault/mediahub-knowledge."""
    v = tmp_path / "vault"
    v.mkdir(parents=True, exist_ok=True)
    return v


def test_export_writes_notes_and_mocs(db: None, vault: Path) -> None:
    from mediactl.semantic import export

    with get_session() as session:
        result = export.export_vault(session, vault)

    sub = vault / "mediahub-knowledge"
    assert (sub / "notes" / "kn_aaa.md").exists()
    assert (sub / "notes" / "kn_bbb.md").exists()
    # topics/project.md lists A (record kn_aaa has topic "project")
    assert "kn_aaa" in (sub / "topics" / "project.md").read_text(encoding="utf-8")
    # entities/alice.md lists A (Alice is shared by both records)
    assert "kn_aaa" in (sub / "entities" / "alice.md").read_text(encoding="utf-8")
    assert result["written"] > 0


def test_note_has_frontmatter_and_wikilink(db: None, vault: Path) -> None:
    from mediactl.semantic import export

    with get_session() as session:
        export.export_vault(session, vault)

    note = (vault / "mediahub-knowledge" / "notes" / "kn_aaa.md").read_text(encoding="utf-8")
    # Frontmatter block (between the first two ---) carries knowledge_id.
    frontmatter = note.split("---", 2)[1]
    assert "knowledge_id" in frontmatter and "kn_aaa" in frontmatter
    # Related section wikilinks the other record of the A->B edge.
    assert "[[kn_bbb]]" in note


def test_export_is_idempotent(db: None, vault: Path) -> None:
    from mediactl.semantic import export

    with get_session() as session:
        first = export.export_vault(session, vault)
    with get_session() as session:
        second = export.export_vault(session, vault)

    assert first["written"] > 0
    assert second["written"] == 0
    assert second["unchanged"] > 0


def test_export_does_not_clobber_user_edited_note(db: None, vault: Path) -> None:
    from mediactl.semantic import export

    with get_session() as session:
        export.export_vault(session, vault)

    note_path = vault / "mediahub-knowledge" / "notes" / "kn_aaa.md"
    original = note_path.read_text(encoding="utf-8")
    # Simulate a user editing the derived note.
    note_path.write_text(original + "\nuser edit line\n", encoding="utf-8")

    with get_session() as session:
        result = export.export_vault(session, vault)

    after = note_path.read_text(encoding="utf-8")
    # Review Focus #1: the user's line must survive; we never overwrite.
    assert "user edit line" in after
    assert result["user_edited"] >= 1


def test_export_dry_run_writes_nothing(db: None, vault: Path) -> None:
    from mediactl.semantic import export

    with get_session() as session:
        result = export.export_vault(session, vault, dry_run=True)

    assert result["dry_run"] is True
    # Counts are computed as if we would write...
    assert result["written"] > 0
    # ...but nothing is actually placed on disk.
    assert not list(vault.rglob("*.md"))


def test_export_never_touches_outside_subfolder(db: None, vault: Path) -> None:
    from mediactl.semantic import export

    user_note = vault / "my-note.md"
    user_note.write_text("user's own note\n", encoding="utf-8")

    with get_session() as session:
        export.export_vault(session, vault)

    # A pre-existing note at the vault root is untouched.
    assert user_note.read_text(encoding="utf-8") == "user's own note\n"


def test_export_counts_orphaned_never_deletes(db: None, vault: Path) -> None:
    from mediactl.semantic import export

    with get_session() as session:
        first = export.export_vault(session, vault)

    # A note that no active record maps to (e.g. its record was removed or
    # marked stale) is an orphan: counted, but never deleted.
    sub = vault / "mediahub-knowledge"
    orphan = sub / "notes" / "kn_orphan.md"
    orphan.write_text("orphaned note\n", encoding="utf-8")

    with get_session() as session:
        second = export.export_vault(session, vault)

    assert first["orphaned"] == 0
    assert second["orphaned"] >= 1
    # The orphan is counted but left on disk — never deleted.
    assert orphan.exists()
    assert orphan.read_text(encoding="utf-8") == "orphaned note\n"


def test_export_related_excludes_rejected_and_stale(tmp_path: Path, vault: Path) -> None:
    """A note's Related links exclude rejected edges and stale-endpoint edges.

    Record A has (a) a REJECTED edge to B and (b) a confirmed edge to STALE C.
    Neither is active, so A's exported note must wikilink neither B nor C.
    """
    from mediactl.semantic import export

    init_db(tmp_path / "test.db", embedding_dimension=DIM)
    with get_session() as session:
        a = _add_record(
            session, "kn_aaa", "a" * 64, title="Record A", summary="s.",
            topics=["project"], entities_json=None,
            processed_at="2026-01-01T00:00:00+00:00",
        )
        b = _add_record(
            session, "kn_bbb", "b" * 64, title="Record B", summary="s.",
            topics=["project"], entities_json=None,
            processed_at="2026-01-02T00:00:00+00:00",
        )
        c = _add_record(
            session, "kn_ccc", "c" * 64, title="Record C", summary="s.",
            topics=["project"], entities_json=None,
            processed_at="2026-01-03T00:00:00+00:00", status="stale",
        )
        # A->B rejected; A->C confirmed but C is stale. Neither edge is active.
        session.add(
            Relationship(
                source_record_id=a, target_record_id=b, type="same_topic",
                justification="Rejected.", confidence=0.8, status="rejected",
                created_at="2026-01-03T00:00:00+00:00",
            )
        )
        session.add(
            Relationship(
                source_record_id=a, target_record_id=c, type="same_topic",
                justification="Confirmed.", confidence=0.8, status="confirmed",
                created_at="2026-01-03T00:00:00+00:00",
            )
        )
        session.commit()

    with get_session() as session:
        export.export_vault(session, vault)

    note = (vault / "mediahub-knowledge" / "notes" / "kn_aaa.md").read_text(encoding="utf-8")
    # Neither the rejected endpoint (B) nor the stale endpoint (C) is wikilinked.
    assert "[[kn_bbb]]" not in note
    assert "[[kn_ccc]]" not in note
