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

Shared scan engine.

The actual scan loop lives here (not in cli.py) so that both the CLI and the
web dashboard can run a scan against the same index. The CLI passes a callback
that drives its rich Progress bar; the webapp passes one that updates an in-
memory job record polled by the browser.

The function is synchronous and blocking — callers that need to keep serving
requests (the webapp) run it in a background thread.
"""
from __future__ import annotations

import json
from collections.abc import Callable
from dataclasses import dataclass, field
from datetime import UTC, datetime
from pathlib import Path

import structlog
from sqlmodel import Session, select

from mediactl.config import Config
from mediactl.db.models import PATH_TYPE_LOCAL, PATH_TYPE_REMOTE, File, Scan

log = structlog.get_logger()


def _now() -> str:
    return datetime.now(tz=UTC).isoformat()


def _open_entry(entry):
    """Open a scanned entry's content as a binary stream, local or SMB.

    SMB handles use buffering=0 so that reads reach the SMB layer directly
    (smbclient's default interposes a 64 KiB BufferedReader).
    """
    if entry.is_local:
        return Path(entry.path).open("rb")

    import smbclient  # type: ignore[import-untyped]

    from mediactl.scanner.smb import parse_smb_uri

    host, share, subpath = parse_smb_uri(entry.smb_uri)
    unc = "\\\\" + host + "\\" + share + subpath.replace("/", "\\")
    return smbclient.open_file(unc, mode="rb", buffering=0)


@dataclass
class ScanResult:
    """Outcome of a scan run."""

    files_scanned: int = 0
    files_updated: int = 0
    errors: int = 0
    dry_run: bool = False
    scan_id: int | None = None


@dataclass
class ScanOptions:
    """Parameters for a scan run (mirrors the CLI flags)."""

    target: str | None = None
    resume: bool = False
    dry_run: bool = False
    exclude: list[str] = field(default_factory=list)
    workers: int = 0  # 0 = use config value
    extract_metadata: bool = True
    smb_username: str | None = None
    smb_password: str | None = None


def run_scan(
    cfg: Config,
    options: ScanOptions | None = None,
    on_progress: Callable[[int, str], None] | None = None,
) -> ScanResult:
    """Run a scan against the configured index.

    Args:
        cfg: Validated config (provides db_path, smb/local target, scanner settings).
        options: Scan parameters; defaults to a plain full scan of the configured target.
        on_progress: Optional callback invoked per file as (files_scanned, current_filename).

    Returns:
        ScanResult with counts. Raises on fatal errors (e.g. SMB auth failure).

    The caller is responsible for having initialised the DB (init_db) — this
    function opens its own session via get_session().
    """
    from mediactl.db.session import get_session
    from mediactl.fingerprint import hash_stream_partial

    opts = options or ScanOptions()
    if on_progress is None:
        on_progress = lambda _n, _name: None  # noqa: E731

    # Determine scan target.
    scan_target = opts.target
    use_smb = False
    if scan_target is None:
        if cfg.use_smb:
            scan_target = f"smb://{cfg.smb.host}/{cfg.smb.share}"
            use_smb = True
        elif cfg.local.path:
            scan_target = cfg.local.path
        else:
            raise ValueError("No scan target. Provide a target or configure smb/local in config.")
    elif scan_target.lower().startswith("smb://"):
        use_smb = True

    effective_workers = opts.workers if opts.workers > 0 else cfg.scanner.workers
    effective_exclude = list(opts.exclude or []) + cfg.scanner.exclude

    # Build scanner.
    from mediactl.scanner.base import BaseScanner

    scanner: BaseScanner
    if use_smb:
        from mediactl.scanner.smb import SMBScanner

        smb_user = opts.smb_username or cfg.smb.username
        smb_pass = opts.smb_password or cfg.smb.password
        if not smb_user or not smb_pass:
            raise ValueError(
                "SMB credentials are required for SMB scans. Set MEDIACTL_SMB_USER/"
                "MEDIACTL_SMB_PASS or configure smb.username/smb.password."
            )
        scanner = SMBScanner(
            username=smb_user,
            password=smb_pass,
            exclude_patterns=effective_exclude,
            max_depth=cfg.scanner.max_depth,
            workers=effective_workers,
        )
    else:
        from mediactl.scanner.local import LocalScanner

        scanner = LocalScanner(
            exclude_patterns=effective_exclude,
            max_depth=cfg.scanner.max_depth,
            workers=effective_workers,
        )

    # Metadata extractor plugins (local files only).
    plugins = []
    if opts.extract_metadata:
        from mediactl.metadata.audio import AudioMetadataPlugin
        from mediactl.metadata.documents import DocumentMetadataPlugin
        from mediactl.metadata.images import ImageMetadataPlugin
        from mediactl.metadata.video import VideoMetadataPlugin

        plugins = [
            ImageMetadataPlugin(),
            VideoMetadataPlugin(),
            AudioMetadataPlugin(),
            DocumentMetadataPlugin(),
        ]

    result = ScanResult(dry_run=opts.dry_run)

    with get_session() as session:
        scan_record = Scan(started_at=_now())
        if not opts.dry_run:
            session.add(scan_record)
            session.commit()
            session.refresh(scan_record)
        result.scan_id = scan_record.id

        try:
            for entry in scanner.scan(scan_target):
                on_progress(result.files_scanned + 1, entry.filename)
                result.files_scanned += 1

                try:
                    existing = session.exec(select(File).where(File.path == entry.path)).first()

                    if existing and opts.resume:
                        continue

                    now = _now()
                    path_type = PATH_TYPE_LOCAL if entry.is_local else PATH_TYPE_REMOTE

                    if existing:
                        existing.size_bytes = entry.size_bytes
                        existing.modified_at = entry.modified_at
                        existing.last_seen_at = now
                        existing.scan_status = "indexed"
                        existing.path_type = path_type
                        db_file = existing
                    else:
                        db_file = File(
                            path=entry.path,
                            smb_uri=entry.smb_uri,
                            path_type=path_type,
                            filename=entry.filename,
                            extension=entry.extension,
                            size_bytes=entry.size_bytes,
                            created_at=entry.created_at,
                            modified_at=entry.modified_at,
                            first_seen_at=now,
                            last_seen_at=now,
                            indexed_at=now,
                            scan_status="indexed",
                        )

                    # Stage 2 of the dedupe funnel: partial hash only. Full hashes
                    # are deferred to `dedupe`, which reads whole files only for the
                    # rows that actually collide on (size_bytes, partial_md5).
                    if not opts.dry_run:
                        try:
                            with _open_entry(entry) as fh:
                                partial = hash_stream_partial(fh)
                            if db_file.partial_md5 and db_file.partial_md5 != partial:
                                db_file.md5 = None
                                db_file.sha256 = None
                            db_file.partial_md5 = partial
                        except Exception as exc:
                            log.warning("scan.hash_error", path=entry.path, error=str(exc))

                    if opts.extract_metadata and plugins and not opts.dry_run and entry.is_local:
                        for plugin in plugins:
                            if plugin.supports(entry.extension):
                                try:
                                    meta = plugin.process(Path(entry.path))
                                    if not db_file.mime_type and meta.get("format"):
                                        db_file.mime_type = meta.get("format", "").lower()
                                    if meta:
                                        db_file.extra_metadata = json.dumps(meta, default=str)
                                except Exception as exc:
                                    log.warning("scan.metadata_error", path=entry.path, error=str(exc))
                                break

                    if not opts.dry_run:
                        session.add(db_file)
                        if result.files_scanned % 500 == 0:
                            session.commit()
                        result.files_updated += 1

                except Exception as exc:
                    result.errors += 1
                    log.error("scan.file_error", path=entry.path, error=str(exc))

            if not opts.dry_run:
                session.commit()
                scan_record.completed_at = _now()
                scan_record.files_scanned = result.files_scanned
                scan_record.files_updated = result.files_updated
                scan_record.errors_count = result.errors
                session.add(scan_record)
                session.commit()

        except Exception as exc:
            # Surface SMB auth failures with an actionable message.
            if use_smb and ("SMBAuthenticationError" in str(exc) or "SpnegoError" in str(exc)):
                raise ValueError(
                    "SMB authentication failed. Verify credentials and SMB auth support on the "
                    "server (include domain in username if needed, e.g. DOMAIN\\user)."
                ) from exc
            raise

    return result
