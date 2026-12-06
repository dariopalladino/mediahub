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

Read-only query helpers over the mediactl index (mediahub.db).

Plain functions over a SQLModel Session — no MCP or Pydantic dependency, so
this module is independently testable and reusable by both the CLI
(`find`/`stats`) and mediactl/mcp_server.py. This is the single query surface
for the index; the graph DB this superseded duplicated these same lookups in a
second SQLite file for no benefit — see README.md.
"""
from __future__ import annotations

import json
from dataclasses import dataclass, field
from typing import Any

from sqlmodel import Session, select

from mediactl.db.models import File, FileTag, Scan, Tag

# Internal fetch cap for prefix-scanned queries (list_directory), applied before
# any Python-side filtering/limiting so a huge subtree can't be scanned unbounded.
_FETCH_CAP = 5000


@dataclass
class IndexStats:
    total_files: int
    total_size_bytes: int
    duplicate_files: int
    duplicate_size_bytes: int
    by_extension: dict[str, int] = field(default_factory=dict)


def _load_extra_metadata(f: File) -> dict[str, Any]:
    if not f.extra_metadata:
        return {}
    try:
        loaded = json.loads(f.extra_metadata)
    except (TypeError, ValueError):
        return {}
    return loaded if isinstance(loaded, dict) else {}


def tags_for_file(session: Session, file_id: int) -> list[str]:
    rows = session.exec(
        select(Tag.name).join(FileTag, FileTag.tag_id == Tag.id).where(FileTag.file_id == file_id)  # type: ignore[arg-type]
    ).all()
    return list(rows)


def file_to_dict(session: Session, f: File, *, include_tags: bool = True) -> dict[str, Any]:
    """Full JSON-safe representation of one indexed file, including whatever
    metadata plugins extracted (EXIF, dimensions, duration, ID3 tags, ...).
    """
    data: dict[str, Any] = {
        "id": f.id,
        "path": f.path,
        "smb_uri": f.smb_uri,
        "path_type": f.path_type,
        "filename": f.filename,
        "extension": f.extension,
        "size_bytes": f.size_bytes,
        "mime_type": f.mime_type,
        "created_at": f.created_at,
        "modified_at": f.modified_at,
        "md5": f.md5,
        "sha256": f.sha256,
        "is_duplicate": bool(f.is_duplicate),
        "scan_status": f.scan_status,
        "indexed_at": f.indexed_at,
        "metadata": _load_extra_metadata(f),
    }
    if f.is_duplicate and f.canonical_file_id:
        canonical = session.get(File, f.canonical_file_id)
        data["canonical_path"] = canonical.path if canonical else None
    if include_tags and f.id is not None:
        data["tags"] = tags_for_file(session, f.id)
    return data


def find_files(session: Session, query: str, *, limit: int = 20) -> list[File]:
    """Search indexed files by filename or path substring."""
    stmt = (
        select(File)
        .where((File.filename.contains(query)) | (File.path.contains(query)))  # type: ignore[attr-defined]
        .limit(limit)
    )
    return list(session.exec(stmt).all())


def get_file_by_path(session: Session, path: str) -> File | None:
    """Exact path (or SMB URI) lookup."""
    return session.exec(select(File).where(File.path == path)).first()


def list_directory(
    session: Session, dir_path: str, *, recursive: bool = False, limit: int = 200
) -> list[File]:
    """List indexed files under dir_path.

    Non-recursive: only direct children of dir_path.
    Recursive: every indexed file anywhere under dir_path.

    Note: path components containing a literal '%' or '_' are not escaped and
    may over-match (e.g. "/media/100%/" also matches "/media/100x/") — a rare
    edge case for typical media library paths, not fixed here.
    """
    prefix = dir_path.rstrip("/") + "/"
    stmt = select(File).where(File.path.startswith(prefix)).limit(_FETCH_CAP)  # type: ignore[attr-defined]
    rows = list(session.exec(stmt).all())

    if not recursive:
        rows = [f for f in rows if "/" not in f.path[len(prefix):]]

    return rows[:limit]


def find_duplicates(session: Session, path: str) -> list[File]:
    """Return every file sharing the same content hash as the file at `path`,
    including the file itself. Empty if the file isn't indexed or has no hash.
    """
    target = get_file_by_path(session, path)
    if target is None or not target.sha256:
        return []
    stmt = select(File).where(File.sha256 == target.sha256)
    return list(session.exec(stmt).all())


def duplicate_counts_for_ids(
    session: Session, file_ids: list[int]
) -> dict[int, int]:
    """Map each given file id to how many *other* indexed files share its content
    hash (its duplicate count). Files with no full hash, or a unique hash, map to
    0. One grouped query over the whole set — no per-row round trips, so it is
    cheap to call for a page of files.

    The count is the size of the file's duplicate group minus one (itself). A
    canonical and its duplicates all report the same count, since they share a
    hash; that is "how many copies of this content exist besides me".
    """
    if not file_ids:
        return {}

    from sqlalchemy import func

    # Map each requested id to its hash (only the rows we were asked about).
    fid_sha = {fid: sha for fid, sha in session.exec(
        select(File.id, File.sha256).where(File.id.in_(file_ids))  # type: ignore[arg-type]
    ).all()}

    # Group sizes over the WHOLE table for those hashes — a file's duplicate
    # count is its group size minus one, and the rest of the group may live on
    # other pages entirely.
    shas = sorted({sha for sha in fid_sha.values() if sha is not None})
    group_size: dict[str, int] = {}
    if shas:
        for sha, n in session.exec(
            select(File.sha256, func.count())  # type: ignore[arg-type]
            .where(File.sha256.in_(shas))  # type: ignore[attr-defined]
            .group_by(File.sha256)  # type: ignore[arg-type]
        ).all():
            group_size[sha] = n

    return {
        fid: (max(0, group_size[fid_sha[fid]] - 1) if fid_sha.get(fid) else 0)
        for fid in file_ids
    }


def duplicates_for_file(session: Session, file_id: int) -> list[File]:
    """Every *other* indexed file sharing the same content hash as `file_id`.

    Empty when the file has no full hash or is unique. The file itself is not
    included — this is the list shown in the detail view's "Duplicates" section.
    """
    f = get_file_by_id(session, file_id)
    if f is None or not f.sha256:
        return []
    stmt = select(File).where(  # type: ignore[arg-type]
        File.sha256 == f.sha256,  # type: ignore[attr-defined]
        File.id != file_id,  # type: ignore[attr-defined]
    )
    return list(session.exec(stmt).all())


def stage_delete_file(session: Session, file_id: int) -> File | None:
    """Stage the index-side effects of deleting one file, WITHOUT committing.

    This is the first half of a destructive delete. It performs every change to
    the index that deleting `file_id` implies, but leaves them uncommitted so the
    caller can delete the actual file on disk / NAS and then commit — or let the
    session roll back if the file deletion fails. The caller MUST either commit
    or abandon the session; this function never commits on its own.

    Index changes staged:
      * The file's tag associations are removed (file_tags.file_id FK).
      * If the deleted file was the canonical of its duplicate group, a new
        canonical is promoted from the remaining members using the same rule as
        dedupe (oldest created_at, then shortest path depth, then metadata
        completeness, then lexicographic path). The promoted file becomes the
        canonical (is_duplicate=0, canonical_file_id=None) and every other
        surviving member is repointed at it. If no members remain, there is
        nothing to promote.
      * The file's own row is deleted.

    Returns the deleted File (so the caller knows its path_type / smb_uri /
    path for the on-disk removal), or None if no row had that id.
    """
    f = get_file_by_id(session, file_id)
    if f is None:
        return None

    # Tag associations first (file_tags.file_id -> files.id, FK enforced).
    for ft in session.exec(
        select(FileTag).where(FileTag.file_id == file_id)  # type: ignore[arg-type]
    ).all():
        session.delete(ft)

    # If this file was a canonical, promote the next in-line duplicate so its
    # group keeps exactly one canonical. Only relevant when it had a hash and at
    # least one other member survives the delete.
    if f.sha256:
        survivors = list(
            session.exec(
                select(File).where(  # type: ignore[arg-type]
                    File.sha256 == f.sha256,  # type: ignore[attr-defined]
                    File.id != file_id,  # type: ignore[attr-defined]
                )
            ).all()
        )
        if survivors:
            from mediactl.dedupe import select_canonical

            new_canonical = select_canonical(survivors)
            for s in survivors:
                if s.id == new_canonical.id:
                    s.is_duplicate = 0
                    s.canonical_file_id = None
                else:
                    s.is_duplicate = 1
                    s.canonical_file_id = new_canonical.id
                session.add(s)

    # Every file that pointed at this row as its canonical shares its hash, so the
    # promotion above already repointed all of them (or there were none). No
    # separate sweep is needed — and one would be wrong here, since the session
    # runs with autoflush=False and a re-query would read pre-promotion values.

    session.delete(f)
    return f


def delete_preview(session: Session, file_id: int) -> dict[str, Any] | None:
    """Read-only preview of what a destructive delete of `file_id` would do.

    This is the confirm-dialog companion to :func:`stage_delete_file`: it computes
    exactly what that function would change, without staging or committing anything.
    It reuses the same ``select_canonical`` call so the "which copy gets promoted"
    answer can never drift from what the real delete does.

    Returns None if no row had that id, else a dict with:
      * ``is_canonical`` — True when this file is the canonical of a duplicate group
        that has at least one other member, i.e. deleting it triggers promotion.
      * ``promoted`` — when ``is_canonical``, the file that would become the new
        canonical (id/path/filename); None when there is nothing to promote.
      * ``remaining`` — how many other copies of this content would remain after the
        delete (0 when unique).
    """
    f = get_file_by_id(session, file_id)
    if f is None:
        return None

    survivors: list[File] = []
    if f.sha256:
        survivors = list(
            session.exec(
                select(File).where(  # type: ignore[arg-type]
                    File.sha256 == f.sha256,  # type: ignore[attr-defined]
                    File.id != file_id,  # type: ignore[attr-defined]
                )
            ).all()
        )

    # A promotion is user-visible only when the deleted file IS the canonical and
    # at least one other copy survives. (Deleting a duplicate re-selects over the
    # survivors but lands on the existing canonical — a no-op — so we don't surface it.)
    is_canonical = (not f.is_duplicate) and bool(survivors)

    promoted: dict[str, Any] | None = None
    if is_canonical:
        from mediactl.dedupe import select_canonical

        new_canonical = select_canonical(survivors)
        promoted = {
            "id": new_canonical.id,
            "path": new_canonical.path,
            "filename": new_canonical.filename,
        }

    return {
        "is_canonical": is_canonical,
        "promoted": promoted,
        "remaining": len(survivors),
    }


def get_file_by_id(session: Session, file_id: int) -> File | None:
    """Exact primary-key lookup for one indexed file."""
    return session.get(File, file_id)


def list_scans(session: Session, *, limit: int = 50) -> list[Scan]:
    """Most recent scan runs first, for the activity feed."""
    stmt = select(Scan).order_by(Scan.started_at.desc()).limit(limit)  # type: ignore[attr-defined]
    return list(session.exec(stmt).all())


def get_stats(session: Session) -> IndexStats:
    """Summary statistics over the indexed files."""
    indexed = list(session.exec(select(File).where(File.scan_status == "indexed")).all())
    dups = [f for f in indexed if f.is_duplicate]

    by_ext: dict[str, int] = {}
    for f in indexed:
        ext = f.extension or "unknown"
        by_ext[ext] = by_ext.get(ext, 0) + 1

    return IndexStats(
        total_files=len(indexed),
        total_size_bytes=sum(f.size_bytes or 0 for f in indexed),
        duplicate_files=len(dups),
        duplicate_size_bytes=sum(f.size_bytes or 0 for f in dups),
        by_extension=by_ext,
    )
