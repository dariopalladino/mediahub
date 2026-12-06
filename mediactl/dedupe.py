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

Duplicate detection and canonical file selection.

Algorithm (per spec):
1. Group files by size (fast pre-filter — size 0 files excluded)
2. Within same-size group: compute partial MD5 (first 4 MB)
3. Within same partial-MD5 group: compute full SHA256
4. Files with identical SHA256 are duplicates

Canonical selection rules (per spec):
1. Oldest creation date
2. Shortest path depth
3. Largest metadata completeness (proxy: non-null field count)
4. Deterministic tie-breaker: lexicographic path sort
"""
from __future__ import annotations

from collections import defaultdict
from collections.abc import Callable
from pathlib import Path

import structlog
from sqlmodel import Session, select

from mediactl.db.models import PATH_TYPE_LOCAL, PATH_TYPE_REMOTE, File
from mediactl.fingerprint import hash_file_full, hash_stream_full, hash_stream_partial

log = structlog.get_logger()

# Hosts we've already called smbclient.register_session() for in this process.
# dedupe walks DB rows rather than a live scanner.scan(), so — unlike
# SMBScanner — nothing registers a session before the first open; every host
# seen among path_type == 'remote' rows needs one registered exactly once.
_smb_registered_hosts: set[str] = set()


def _ensure_smb_session(host: str, username: str, password: str) -> None:
    if host in _smb_registered_hosts:
        return
    import smbclient  # type: ignore[import-untyped]

    smbclient.register_session(host, username=username or None, password=password or None)
    _smb_registered_hosts.add(host)


def _open_file_stream(f: File, smb_username: str = "", smb_password: str = ""):
    """Open an indexed File's content as a binary stream, local or SMB.

    Which path this takes is decided by path_type, not by re-deriving it from
    smb_uri — path_type is the column the scanner populates for exactly this
    purpose.
    """
    if f.path_type == PATH_TYPE_REMOTE:
        import smbclient  # type: ignore[import-untyped]

        from mediactl.scanner.smb import parse_smb_uri

        host, share, subpath = parse_smb_uri(f.smb_uri)
        _ensure_smb_session(host, smb_username, smb_password)
        unc = "\\\\" + host + "\\" + share + subpath.replace("/", "\\")
        return smbclient.open_file(unc, mode="rb", buffering=0)
    return Path(f.path).open("rb")


def _ensure_partial_hash(f: File, smb_username: str = "", smb_password: str = "") -> bool:
    """Fill in partial_md5 for a file that is missing it.

    Only reaches the disk/wire for files that already share a size with another
    file, and reads at most PARTIAL_HASH_BYTES. Best effort: a file we cannot
    open keeps a null fingerprint and is simply not matched.
    """
    if f.partial_md5:
        return True
    try:
        with _open_file_stream(f, smb_username, smb_password) as fh:
            f.partial_md5 = hash_stream_partial(fh)
        return True
    except Exception as exc:
        log.warning("dedupe.partial_hash_error", path=f.path, error=str(exc))
        return False


def _ensure_full_hash(f: File, smb_username: str = "", smb_password: str = "") -> bool:
    """Fill in md5/sha256 for a file that survived the funnel.

    This is the only place that reads a whole file. Returns True if the record
    now carries a usable sha256.
    """
    if f.sha256:
        return True
    try:
        with _open_file_stream(f, smb_username, smb_password) as fh:
            f.md5, f.sha256 = hash_stream_full(fh)
        return True
    except Exception as exc:
        log.error("dedupe.hash_error", path=f.path, error=str(exc))
        return False


def run_dedupe(
    session: Session,
    dry_run: bool = False,
    smb_username: str = "",
    smb_password: str = "",
    on_progress: Callable[[str, int], None] | None = None,
) -> dict[str, list[int]]:
    """Run full duplicate detection pipeline.

    Runs the three-stage funnel from the spec, so that whole files are only
    ever read when cheaper evidence says they might genuinely collide:

      1. group by exact size_bytes  (no I/O)
      2. split on partial_md5, the first 4 MB  (no I/O; recorded at scan time)
      3. full MD5 + SHA256 for the survivors only

    Marks duplicates in the DB and returns dict of sha256 -> [file_id, ...] for
    groups with >1 file.

    Args:
        session: Active DB session.
        dry_run: If True, detect only — do not write to DB.
        smb_username: Credentials for path_type == 'remote' rows, if any.
        smb_password: Credentials for path_type == 'remote' rows, if any.

    Returns:
        Dict mapping sha256 -> list of file IDs (all files in duplicate group).
    """
    log.info("dedupe.start", dry_run=dry_run)

    def _progress(stage: str, n: int) -> None:
        if on_progress is not None:
            on_progress(stage, n)

    _progress("loading", 0)
    stmt = select(File).where(File.scan_status == "indexed")
    files = session.exec(stmt).all()

    # Stage 1 — group by exact size. Two files of different lengths cannot be
    # identical, so a file with a unique size is eliminated for zero I/O. On a
    # media library this discards the large majority of the corpus outright.
    size_groups: dict[int | None, list[File]] = defaultdict(list)
    for f in files:
        size_groups[f.size_bytes].append(f)
    size_candidates = [
        g for size, g in size_groups.items() if size is not None and len(g) > 1
    ]

    # Stage 2 — split each size group on the partial (first 4 MB) MD5 recorded
    # at scan time. Normally zero I/O: the value is already in the database.
    partial_candidates: list[list[File]] = []
    partial_hashed = 0
    for group in size_candidates:
        unknown = [f for f in group if not f.sha256]

        if not unknown:
            # Every row here already carries a full hash — stage 3 will group
            # them without reading a byte.
            partial_candidates.append(group)
            continue

        if len(unknown) != len(group):
            # Mixed group: rows predating the partial fingerprint carry a full
            # sha256 but no partial_md5, so there is no cheap way to compare
            # them against freshly scanned rows. Fall back to hashing the whole
            # size group rather than silently missing a duplicate.
            partial_candidates.append(group)
            continue

        for f in unknown:
            if not f.partial_md5 and _ensure_partial_hash(f, smb_username, smb_password):
                partial_hashed += 1
                _progress("partial", partial_hashed)
                if not dry_run:
                    session.add(f)

        by_partial: dict[str | None, list[File]] = defaultdict(list)
        for f in group:
            by_partial[f.partial_md5].append(f)
        partial_candidates.extend(
            g for key, g in by_partial.items() if key is not None and len(g) > 1
        )

    # Stage 3 — only now read whole files, and only for the survivors.
    hashed = 0
    sha_groups: dict[str, list[File]] = defaultdict(list)
    for group in partial_candidates:
        for f in group:
            had_hash = bool(f.sha256)
            if not _ensure_full_hash(f, smb_username, smb_password):
                continue
            if not had_hash:
                hashed += 1
                _progress("full", hashed)
                if not dry_run:
                    session.add(f)
            sha_groups[f.sha256].append(f)

    log.info(
        "dedupe.funnel",
        indexed=len(files),
        after_size=sum(len(g) for g in size_candidates),
        after_partial=sum(len(g) for g in partial_candidates),
        partially_hashed=partial_hashed,
        fully_hashed=hashed,
    )

    duplicate_groups: dict[str, list[int]] = {}
    updated = 0

    for sha256, group in sha_groups.items():
        if len(group) <= 1:
            continue

        canonical = select_canonical(group)
        duplicate_groups[sha256] = [f.id for f in group if f.id is not None]

        if not dry_run:
            for f in group:
                if f.id == canonical.id:
                    f.is_duplicate = 0
                    f.canonical_file_id = None
                else:
                    f.is_duplicate = 1
                    f.canonical_file_id = canonical.id
                session.add(f)
                updated += 1

    if not dry_run:
        session.commit()
        log.info("dedupe.complete", groups=len(duplicate_groups), records_updated=updated)
    else:
        log.info("dedupe.dry_run_complete", groups=len(duplicate_groups))

    return duplicate_groups


def select_canonical(group: list[File]) -> File:
    """Select the canonical file from a duplicate group.

    Rules (per spec):
    1. Oldest creation date (earliest created_at)
    2. Shortest path depth
    3. Highest non-null field count (proxy for metadata completeness)
    4. Lexicographic path sort (deterministic tie-breaker)
    """

    def sort_key(f: File):
        # created_at: None sorts last (treat as far future)
        ts = f.created_at or "9999-12-31"
        depth = len(Path(f.path).parts) if f.path else 999
        # metadata completeness: count non-null optional fields
        completeness = -sum(1 for v in [f.md5, f.sha256, f.mime_type, f.modified_at, f.created_at] if v is not None)
        return (ts, depth, completeness, f.path or "")

    return min(group, key=sort_key)


def compute_missing_hashes(session: Session, dry_run: bool = False) -> int:
    """Compute MD5/SHA256 for all indexed files missing hashes.

    Only processes path_type == 'local' rows: this opens files directly via
    Path, not through the SMB-aware _open_file_stream. Remote rows get their
    full hash from run_dedupe's funnel instead, which does go through
    _open_file_stream.
    Returns count of files hashed.
    """
    stmt = select(File).where(
        File.sha256 == None,  # noqa: E711
        File.path_type == PATH_TYPE_LOCAL,
        File.scan_status == "indexed",
    )
    files = session.exec(stmt).all()
    count = 0

    for f in files:
        path = Path(f.path)
        if not path.is_file():
            continue
        try:
            md5, sha256 = hash_file_full(path)
            if not dry_run:
                f.md5 = md5
                f.sha256 = sha256
                session.add(f)
            count += 1
        except Exception as exc:
            log.error("dedupe.hash_error", path=f.path, error=str(exc))

    if not dry_run and count:
        session.commit()

    log.info("dedupe.hashes_computed", count=count, dry_run=dry_run)
    return count
