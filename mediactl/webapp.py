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

FastAPI backend for the MediaHub dashboard (web/).

Read-only over the mediactl index, plus a content-streaming endpoint so the
browser can preview files it cannot otherwise reach (the index points at SMB
URIs, which a browser has no way to open directly). The API is the single
browser-facing query surface; it reuses mediactl/query.py for every lookup and
opens the index through a dedicated read-only engine (mode=ro), so it is safe to
run alongside a concurrent `mediactl scan` (WAL supports concurrent readers).

Endpoints:
    GET /api/health            liveness + index path
    GET /api/stats             KPI numbers + extension breakdown
    GET /api/files             paginated, searchable, filterable file table
                               (each item carries duplicate_count)
    GET /api/file/{id}         full detail for one indexed file (+ duplicate_count)
    GET /api/file/{id}/duplicates   the other files sharing its content hash
    DELETE /api/file/{id}      remove one file from the index (token-protected;
                               index-only — never deletes the file on disk/NAS)
    GET /api/activity          recent scan runs (activity feed)
    GET /api/content/{id}      stream file bytes, with HTTP Range support so
                               <video>/<audio> can seek
    GET /api/knowledge         paginated knowledge records (read-only)
    GET /api/knowledge/stats   aggregate counts across the knowledge base
    GET /api/knowledge/{id}    full detail for one knowledge record
    GET /api/knowledge/{id}/related  records related via Relationship edges
    GET /api/semantic-jobs     semantic jobs, each with its latest run's status
    GET /api/semantic-jobs/{id}/runs  run history for one semantic job
    POST /api/semantic-jobs    create a named semantic job (token-protected)
    POST /api/semantic-jobs/{id}/run  start a run in a background thread
                               (token-protected; 409 while one is in progress)

Run:  mediactl serve --config config.yaml   (see cli.py)
      or directly: uvicorn mediactl.webapp:create_app --factory ...
"""
from __future__ import annotations

import mimetypes
import os
import re
import secrets
import threading
from collections.abc import Iterator
from contextlib import asynccontextmanager, contextmanager
from pathlib import Path
from typing import TYPE_CHECKING

import structlog
from fastapi import FastAPI, HTTPException, Query, Request
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import Response, StreamingResponse
from fastapi.staticfiles import StaticFiles
from pydantic import BaseModel
from sqlalchemy.exc import IntegrityError
from sqlmodel import Session, select

from mediactl import query
from mediactl.db.models import File
from mediactl.db.session import get_session, init_db, readonly_engine
from mediactl.dedupe import run_dedupe
from mediactl.jobs import JobAlreadyRunning, JobManager
from mediactl.scan import ScanOptions, run_scan
from mediactl.semantic import jobs as semantic_jobs
from mediactl.semantic import query as semantic_query
from mediactl.semantic.jobs import SemanticJobAlreadyRunning
from mediactl.semantic.models import SemanticJob, SemanticJobRun

if TYPE_CHECKING:  # pragma: no cover - annotation only
    from mediactl.config import Config

log = structlog.get_logger()

# Chunk size for content streaming. 1 MiB keeps memory flat while still being
# large enough to amortise SMB round trips.
_CHUNK_SIZE = 1 << 20

# How many times a content stream may re-open its handle after a transient
# mid-read connection drop before giving up. A single NAS blip recovers on the
# first re-open; a few retries ride out brief flapping without hanging a dead NAS.
_STREAM_RETRY_MAX = 3

# Extensions the browser can render natively, grouped by preview kind. Anything
# not listed here falls back to "download" (the OS opens it with its default app).
# mime_type is empty in the index, so extension — not stored mime — drives this.
_IMAGE_EXTS = {"jpg", "jpeg", "png", "gif", "webp", "bmp", "svg"}
_VIDEO_EXTS = {"mp4", "m4v", "webm", "mov", "avi"}
_AUDIO_EXTS = {"mp3", "wav", "ogg", "oga", "opus", "m4a", "aac"}
_PDF_EXTS = {"pdf"}

# A few media types mimetypes.guess_type misses or returns wrong for.
_MIME_OVERRIDES = {
    "jpg": "image/jpeg",
    "jpeg": "image/jpeg",
    "png": "image/png",
    "gif": "image/gif",
    "webp": "image/webp",
    "bmp": "image/bmp",
    "svg": "image/svg+xml",
    "mp4": "video/mp4",
    "m4v": "video/mp4",
    "webm": "video/webm",
    "mov": "video/quicktime",
    "avi": "video/x-msvideo",
    "mp3": "audio/mpeg",
    "wav": "audio/wav",
    "ogg": "audio/ogg",
    "oga": "audio/ogg",
    "opus": "audio/ogg",
    "m4a": "audio/mp4",
    "aac": "audio/aac",
    "pdf": "application/pdf",
}

_RANGE_RE = re.compile(r"bytes=(\d*)-(\d*)")


def _web_root() -> Path | None:
    """Locate the built frontend (web/dist), if it exists.

    Resolution order: $MEDIAHUB_WEB_DIST, then <repo>/web/dist relative to this
    file. Returns None when the frontend hasn't been built, in which case the
    app serves API-only (and / shows a pointer to build it).
    """
    env = os.environ.get("MEDIAHUB_WEB_DIST")
    if env:
        p = Path(env)
        return p if (p / "index.html").is_file() else None
    candidate = Path(__file__).resolve().parent.parent / "web" / "dist"
    return candidate if (candidate / "index.html").is_file() else None


def preview_kind(extension: str | None) -> str:
    """Classify an extension into a browser preview kind.

    Returns one of: image, video, audio, pdf, download.
    """
    ext = (extension or "").lower().lstrip(".")
    if ext in _IMAGE_EXTS:
        return "image"
    if ext in _VIDEO_EXTS:
        return "video"
    if ext in _AUDIO_EXTS:
        return "audio"
    if ext in _PDF_EXTS:
        return "pdf"
    return "download"


def mime_for(extension: str | None) -> str:
    """Best-effort MIME type for an extension (override table first)."""
    ext = (extension or "").lower().lstrip(".")
    if ext in _MIME_OVERRIDES:
        return _MIME_OVERRIDES[ext]
    guessed, _ = mimetypes.guess_type(f"file.{ext}") if ext else (None, None)
    return guessed or "application/octet-stream"


def _smb_unc(smb_uri: str) -> str:
    """Convert an smb://host/share/path URI into a UNC path."""
    from mediactl.scanner.smb import parse_smb_uri

    host, share, subpath = parse_smb_uri(smb_uri)
    return "\\\\" + host + "\\" + share + subpath.replace("/", "\\")


class ContentUnavailable(Exception):
    """Raised when a file's content cannot be opened (missing, or an SMB host
    that is not the configured one). Carries the HTTP status to surface."""

    def __init__(self, message: str, *, status_code: int = 502) -> None:
        super().__init__(message)
        self.status_code = status_code


def _open_file_bytes(f: File, allowed_smb_host: str | None) -> "Iterator[bytes]":
    """Open an indexed file's content as a binary stream, local or SMB.

    Returns an open binary handle; the caller reads and closes it. Kept separate
    so tests can monkeypatch it for local files.

    Security: SMB content is only streamed when the file's host matches
    `allowed_smb_host` (the configured NAS). The index is data, not a command —
    a row whose smb_uri points at an arbitrary host must never cause the user's
    NAS credentials to be sent there, so a mismatched or unconfigured host is
    refused (deny by absence).
    """
    if f.path_type == "remote" and f.smb_uri:
        from mediactl.scanner.smb import parse_smb_uri

        host, _share, _sub = parse_smb_uri(f.smb_uri)
        if not allowed_smb_host or host.lower() != allowed_smb_host.lower():
            raise ContentUnavailable(
                f"Refusing to stream SMB content from {host!r}; only the configured "
                f"SMB host is allowed.",
                status_code=403,
            )

        import smbclient  # type: ignore[import-untyped]

        user = os.getenv("MEDIACTL_SMB_USER") or None
        password = os.getenv("MEDIACTL_SMB_PASS") or None
        smbclient.register_session(host, username=user, password=password)
        return smbclient.open_file(_smb_unc(f.smb_uri), mode="rb", buffering=0)
    return Path(f.path).open("rb")


def _is_transient_stream_error(exc: BaseException) -> bool:
    """True when a mid-stream read error is worth retrying by re-opening the handle.

    Transient: the SMB transport dropped (``SMBConnectionClosed``) or a low-level
    socket ``OSError`` (connection reset, broken pipe). These recover on re-open.

    Deterministic: an SMB server-status error — ``SMBResponseException`` (e.g.
    AccessDenied, NoSuchFile) or its OSError-compatible wrapper ``SMBOSError``,
    which always carries a server NtStatus. Re-opening won't change the server's
    answer, so these must propagate immediately rather than be retried.

    ``SMBOSError`` is an ``OSError``, so it is checked *before* the generic
    ``OSError`` branch — otherwise a server-status error would be misread as a
    transient drop and pointlessly retried.
    """
    try:
        from smbprotocol.exceptions import (  # type: ignore[import-untyped]
            SMBConnectionClosed,
            SMBOSError,
            SMBResponseException,
        )
    except ImportError:  # no SMB stack (local-only deployment)
        return isinstance(exc, OSError)
    if isinstance(exc, (SMBResponseException, SMBOSError)):
        return False  # deterministic server status — do not retry
    return isinstance(exc, (OSError, SMBConnectionClosed))


def _delete_file_on_storage(f: File, allowed_smb_host: str | None) -> None:
    """Delete the actual file from its original location (local disk or SMB).

    Mirrors _open_file_bytes' deny-by-absence host gating: an SMB file is only
    deleted when its smb_uri host matches `allowed_smb_host` (the configured
    NAS). A mismatched or unconfigured host is refused — the index is data, not
    a command, and we must never send NAS credentials to an arbitrary host.

    Idempotent: a file that is already gone (locally or on the NAS) counts as
    success, so deleting an index entry whose file has since been removed still
    works. Raises ContentUnavailable (403) on a host refusal; OSError propagates
    for real I/O failures.
    """
    if f.path_type == "remote" and f.smb_uri:
        from mediactl.scanner.smb import parse_smb_uri

        host, _share, _sub = parse_smb_uri(f.smb_uri)
        if not allowed_smb_host or host.lower() != allowed_smb_host.lower():
            raise ContentUnavailable(
                f"Refusing to delete SMB file on {host!r}; only the configured "
                f"SMB host is allowed.",
                status_code=403,
            )

        import smbclient  # type: ignore[import-untyped]
        from smbprotocol.exceptions import (  # type: ignore[import-untyped]
            NoSuchFile,
            ObjectPathNotFound,
        )

        user = os.getenv("MEDIACTL_SMB_USER") or None
        password = os.getenv("MEDIACTL_SMB_PASS") or None
        smbclient.register_session(host, username=user, password=password)
        try:
            smbclient.remove(_smb_unc(f.smb_uri))
        except (NoSuchFile, ObjectPathNotFound):
            return  # already gone — idempotent success

    else:
        try:
            Path(f.path).unlink()
        except FileNotFoundError:
            return  # already gone — idempotent success


def _parse_range(range_header: str | None, total_size: int) -> tuple[int, int] | None:
    """Parse an HTTP Range header into a (start, end) inclusive byte range.

    Returns None when there is no usable Range header (serve the whole file).
    """
    if not range_header:
        return None
    m = _RANGE_RE.search(range_header)
    if not m:
        return None
    start_s, end_s = m.group(1), m.group(2)

    if not start_s and not end_s:
        return None
    if not start_s:  # suffix range: last N bytes
        length = int(end_s)
        if length == 0:
            return None
        start = max(0, total_size - length)
        end = total_size - 1
    else:
        start = int(start_s)
        end = int(end_s) if end_s else total_size - 1

    if start >= total_size:
        return None  # unsatisfiable; caller returns 416
    end = min(end, total_size - 1)
    return (start, end)


class JobRequest(BaseModel):
    """Body for POST /api/jobs.

    kind: "scan" or "dedupe".
    target: optional scan target override (smb://host/share or a local path).
            Omit to use the configured target. Ignored for dedupe.
    dry_run: detect-only; no writes to the index.
    """

    kind: str
    target: str | None = None
    dry_run: bool = False


def _require_token(request: Request) -> None:
    """Bearer-token gate for the mutating (scan/dedupe) endpoints.

    Fail-closed, matching the deny-by-absence posture used for SMB streaming:
      - $MEDIAHUB_API_TOKEN unset  -> operations are DISABLED (503). A deployed
        instance must set it; an unset token never means "open".
      - set, but the request's bearer token does not match -> 401.

    Comparison is constant-time so a wrong token leaks no timing information.
    """
    expected = os.environ.get("MEDIAHUB_API_TOKEN")
    if not expected:
        raise HTTPException(
            status_code=503,
            detail="Web operations are disabled. Set MEDIAHUB_API_TOKEN to enable scan/dedupe.",
        )
    header = request.headers.get("authorization", "")
    scheme, _, token = header.partition(" ")
    if scheme.lower() != "bearer" or not secrets.compare_digest(token, expected):
        raise HTTPException(status_code=401, detail="Invalid or missing bearer token")


class SemanticJobCreate(BaseModel):
    """Body for POST /api/semantic-jobs."""

    name: str
    filters: dict | None = None
    trigger: str = "manual"
    cron_expr: str | None = None


def _semantic_run_worker(job_id: int, run_id: int) -> None:
    """Background worker for a web-triggered semantic run.

    Module-level (not a closure) so tests can monkeypatch it to a no-op — the
    endpoint only needs to create the run row and launch this thread.

    Runs the pipeline with providers=None, so it builds them from config
    (honouring cfg.semantic.top_k / similarity_threshold) — the same path as a
    CLI run. The CLI remains the primary scheduling surface; this matches its
    behaviour (documented v1 limitation).

    The run row is created and committed by the endpoint before this thread
    starts, so it is visible here on a fresh session. finish_run() commits the
    terminal status; any pipeline failure is recorded as 'failed' with its error.
    """
    try:
        from mediactl.semantic.pipeline import run_pipeline

        run_pipeline(get_session, job_id=job_id)
    except Exception as exc:  # noqa: BLE001 - a failed run must not kill the thread
        log.warning("semantic_run_failed", job_id=job_id, run_id=run_id, error=str(exc))
        with get_session() as session:
            run = session.get(SemanticJobRun, run_id)
            if run is not None:
                semantic_jobs.finish_run(session, run, "failed", error=str(exc))
        return

    with get_session() as session:
        run = session.get(SemanticJobRun, run_id)
        if run is not None:  # pragma: no cover - the endpoint created it moments ago
            semantic_jobs.finish_run(session, run, "completed")


def create_app(
    db_path: Path | None = None,
    allowed_smb_host: str | None = None,
    cfg: "Config | None" = None,
    manager: JobManager | None = None,
) -> FastAPI:
    """Build the MediaHub API app bound to a specific index.

    db_path defaults to $MEDIACTL_DB_PATH or ./mediahub.db so the app can be
    created directly (tests, uvicorn --factory) without a config file.

    allowed_smb_host gates SMB content streaming: only files whose smb_uri host
    matches it may be streamed (see _open_file_bytes). Pass the configured NAS
    host when building from config.

    cfg is required for the mutating job endpoints (scan/dedupe) — it carries
    the scan target and SMB credentials. When omitted, those endpoints return
    503 (the read-only surface still works). manager is the background job
    registry; a fresh one is created when omitted.
    """
    if db_path is None:
        env = os.environ.get("MEDIACTL_DB_PATH")
        db_path = Path(env) if env else Path("./mediahub.db")

    # Jobs (scan/dedupe) write through the module-global read-write engine that
    # init_db() sets up. Only initialise it when cfg is present — i.e. when the
    # mutating endpoints are actually available — so a pure read-only deployment
    # never opens (or creates) a write connection to the index. init_db() also
    # creates the DB file if absent, so a first-ever scan triggered from the web
    # works. WAL lets this writer coexist with the read-only engine below and any
    # concurrent readers.
    if cfg is not None:
        # Thread the embedding dimension so vec_knowledge is created in production,
        # not only in tests. Only when semantic is enabled: a non-semantic deployment
        # must neither require sqlite-vec nor create the table.
        dimension = cfg.semantic.embedding_dimension if cfg.semantic.enabled else None
        init_db(db_path, embedding_dimension=dimension)

    engine = readonly_engine(db_path)

    @contextmanager
    def session_scope() -> Iterator[Session]:
        with Session(engine) as session:
            yield session

    @asynccontextmanager
    async def lifespan(_app: FastAPI):
        # Startup reconcile (Review Focus #4): an interrupted semantic run must not
        # leave assets stuck in 'processing' or runs in 'running'. Only when the
        # read-write engine is available (cfg present) — a pure read-only deployment
        # has no writer and nothing to reconcile.
        if cfg is not None:
            from mediactl.db.session import get_session
            from mediactl.semantic.jobs import reconcile_after_restart

            with get_session() as session:
                reconciled = reconcile_after_restart(session)
            if reconciled:
                log.info("webapp.semantic_reconciled", assets=reconciled)
        log.info("webapp.started", db_path=str(db_path))
        yield
        engine.dispose()

    app = FastAPI(title="MediaHub API", version="1.0", lifespan=lifespan)
    app.add_middleware(
        CORSMiddleware,
        allow_origins=os.getenv("MEDIAHUB_CORS_ORIGINS", "http://localhost:5173,http://127.0.0.1:5173").split(","),
        allow_methods=["GET", "POST", "DELETE"],
        allow_headers=["*"],
    )

    @app.get("/api/health")
    def health() -> dict:
        return {"status": "ok", "db_path": str(db_path)}

    @app.get("/api/stats")
    def stats() -> dict:
        with session_scope() as session:
            s = query.get_stats(session)
        return {
            "total_files": s.total_files,
            "total_size_bytes": s.total_size_bytes,
            "duplicate_files": s.duplicate_files,
            "duplicate_size_bytes": s.duplicate_size_bytes,
            "by_extension": s.by_extension,
        }

    @app.get("/api/files")
    def files(
        q: str | None = Query(None, description="Substring match on filename or path (case-insensitive)"),
        ext: str | None = Query(None, description="Exact extension filter (no dot)"),
        path_type: str | None = Query(None, description="'local' or 'remote'"),
        is_duplicate: bool | None = Query(None, description="Filter to duplicates (true) or unique (false)"),
        sort: str = Query("indexed_at", description="Sort field"),
        order: str = Query("desc", description="'asc' or 'desc'"),
        page: int = Query(1, ge=1),
        per_page: int = Query(50, ge=1, le=200),
    ) -> dict:
        with session_scope() as session:
            from sqlalchemy import func

            conditions = []
            if q:
                like = f"%{q}%"
                conditions.append((File.filename.ilike(like)) | (File.path.ilike(like)))  # type: ignore[attr-defined]
            if ext:
                conditions.append(File.extension == ext.lower().lstrip("."))  # type: ignore[attr-defined]
            if path_type in ("local", "remote"):
                conditions.append(File.path_type == path_type)  # type: ignore[attr-defined]
            if is_duplicate is not None:
                conditions.append(File.is_duplicate == (1 if is_duplicate else 0))  # type: ignore[attr-defined]

            count_stmt = select(func.count()).select_from(File)
            if conditions:
                count_stmt = count_stmt.where(*conditions)
            total = int(session.exec(count_stmt).one())

            stmt = select(File)
            if conditions:
                stmt = stmt.where(*conditions)
            sort_col = getattr(File, sort, File.indexed_at)
            stmt = stmt.order_by(sort_col.desc() if order == "desc" else sort_col.asc())  # type: ignore[attr-defined]
            rows = session.exec(stmt.offset((page - 1) * per_page).limit(per_page)).all()
            items = [query.file_to_dict(session, f) for f in rows]

            # One grouped query gives every row on this page its duplicate count
            # (other files sharing its content hash; 0 when unique).
            counts = query.duplicate_counts_for_ids(
                session, [f.id for f in rows if f.id is not None]
            )
            for item in items:
                item["duplicate_count"] = counts.get(item["id"], 0)

        return {"total": total, "page": page, "per_page": per_page, "items": items}

    @app.get("/api/file/{file_id}")
    def file_detail(file_id: int) -> dict:
        with session_scope() as session:
            f = query.get_file_by_id(session, file_id)
            if f is None:
                raise HTTPException(status_code=404, detail="No indexed file with that id")
            data = query.file_to_dict(session, f)
            data["duplicate_count"] = (
                query.duplicate_counts_for_ids(session, [file_id]).get(file_id, 0)
            )
        return data

    @app.get("/api/file/{file_id}/duplicates")
    def file_duplicates(file_id: int) -> dict:
        """The other indexed files sharing this file's content hash.

        Each item is a full FileRecord (so the UI can open any of them). Empty
        list when the file is unique or has no full hash.
        """
        with session_scope() as session:
            f = query.get_file_by_id(session, file_id)
            if f is None:
                raise HTTPException(status_code=404, detail="No indexed file with that id")
            dups = query.duplicates_for_file(session, file_id)
            items = [query.file_to_dict(session, d) for d in dups]
        return {"items": items}

    @app.get("/api/file/{file_id}/delete-preview")
    def file_delete_preview(file_id: int, request: Request) -> dict:
        """Token-protected preview of a destructive delete, for the confirm dialog.

        Changes nothing — it only reports what deleting this file would do (and, if
        it is a duplicate group's canonical, which copy would be promoted). It reuses
        the same ``select_canonical`` call as the real delete, so the answer can't
        drift. Token-protected like the delete itself: a read-only deployment (no
        token configured) can't delete, so it doesn't need a preview either.
        """
        _require_token(request)
        with session_scope() as session:
            preview = query.delete_preview(session, file_id)
        if preview is None:
            raise HTTPException(status_code=404, detail="No indexed file with that id")
        return preview

    @app.delete("/api/file/{file_id}")
    def delete_file(file_id: int, request: Request) -> dict:
        """Delete one file — from its original location AND the index.

        Token-protected (same gate as scan/dedupe) and **destructive**: it removes
        the actual file from disk (local) or the NAS (SMB), then deletes its index
        record. If the file was the canonical of a duplicate group, the next
        in-line duplicate is promoted to canonical so the group keeps one.

        Ordering for safety: the index changes are *staged* (uncommitted) first,
        then the file is deleted from storage, and only then committed. If the
        storage delete fails, the session rolls back — so we never drop an index
        row for a file that still exists on disk/NAS. A file already gone from
        storage is treated as success (idempotent).

        SMB deletion is gated to the configured NAS host (deny by absence),
        mirroring content streaming. Writes through the module-global read-write
        engine (init_db), which only exists when a config is loaded — so a pure
        read-only deployment returns 503, matching the scan/dedupe endpoints.
        """
        _require_token(request)
        if cfg is None:
            raise HTTPException(
                status_code=503, detail="No config loaded; delete is unavailable."
            )
        with get_session() as session:
            f = query.stage_delete_file(session, file_id)
            if f is None:
                raise HTTPException(status_code=404, detail="No indexed file with that id")
            # Stage the index changes above; now remove the real file. If this
            # raises, get_session() rolls back and no index row is lost.
            try:
                _delete_file_on_storage(f, allowed_smb_host)
            except ContentUnavailable as exc:
                raise HTTPException(status_code=exc.status_code, detail=str(exc)) from exc
            except OSError as exc:
                raise HTTPException(
                    status_code=502, detail=f"Could not delete file from storage: {exc}"
                ) from exc
            session.commit()
        return {"deleted": True, "id": file_id}

    @app.get("/api/activity")
    def activity(limit: int = Query(20, ge=1, le=100)) -> dict:
        with session_scope() as session:
            scans = query.list_scans(session, limit=limit)
        return {
            "items": [
                {
                    "id": s.id,
                    "started_at": s.started_at,
                    "completed_at": s.completed_at,
                    "files_scanned": s.files_scanned,
                    "files_updated": s.files_updated,
                    "errors_count": s.errors_count,
                }
                for s in scans
            ]
        }

    @app.get("/api/content/{file_id}")
    def content(file_id: int, request: Request) -> Response:
        with session_scope() as session:
            f = query.get_file_by_id(session, file_id)
            if f is None:
                raise HTTPException(status_code=404, detail="No indexed file with that id")
            size = f.size_bytes or 0
            ext = f.extension

        mime = mime_for(ext)
        range_spec = _parse_range(request.headers.get("range"), size)

        # Open eagerly so a refusal (e.g. an SMB host that isn't the configured
        # one) surfaces as a clean HTTP status before any bytes are sent.
        try:
            handle = _open_file_bytes(f, allowed_smb_host)
        except ContentUnavailable as exc:
            raise HTTPException(status_code=exc.status_code, detail=str(exc)) from exc
        except OSError as exc:
            raise HTTPException(status_code=502, detail=f"Could not open file content: {exc}") from exc

        def iter_bytes() -> Iterator[bytes]:
            # Stream by absolute file offset so a transient mid-read connection
            # drop can be recovered: re-open the handle and resume from `offset`
            # instead of breaking the stream (which is what made audio playback
            # intermittently fall back to "download"). Deterministic server-status
            # errors are not retried — they propagate immediately.
            start = range_spec[0] if range_spec is not None else 0
            end_exclusive = (range_spec[1] + 1) if range_spec is not None else (size if size > 0 else None)
            offset = start
            cur_handle = handle
            retries = 0
            try:
                while True:
                    if end_exclusive is not None and offset >= end_exclusive:
                        break
                    try:
                        cur_handle.seek(offset)
                        chunk = cur_handle.read(_CHUNK_SIZE)
                    except Exception as exc:  # noqa: BLE001 - classified below
                        if not _is_transient_stream_error(exc) or retries >= _STREAM_RETRY_MAX:
                            raise
                        # Transient drop (NAS blip / idle timeout): re-open and resume.
                        retries += 1
                        log.warning(
                            "content stream for file %d dropped at offset %d; re-opening (attempt %d/%d)",
                            file_id, offset, retries, _STREAM_RETRY_MAX,
                        )
                        try:
                            cur_handle.close()
                        except Exception:  # noqa: BLE001 - best-effort close of a dead handle
                            pass
                        cur_handle = _open_file_bytes(f, allowed_smb_host)
                        continue  # retry the read at the same offset
                    if not chunk:
                        break
                    if end_exclusive is not None and len(chunk) > end_exclusive - offset:
                        chunk = chunk[: end_exclusive - offset]
                    yield chunk
                    offset += len(chunk)
            finally:
                try:
                    cur_handle.close()
                except Exception:  # noqa: BLE001 - best-effort close (may already be closed)
                    pass

        headers = {"Accept-Ranges": "bytes", "Content-Type": mime}
        if range_spec is not None:
            start, end = range_spec
            headers["Content-Range"] = f"bytes {start}-{end}/{size}"
            headers["Content-Length"] = str(end - start + 1)
            return StreamingResponse(iter_bytes(), status_code=206, headers=headers)

        if size > 0:
            headers["Content-Length"] = str(size)
        return StreamingResponse(iter_bytes(), status_code=200, headers=headers)

    # --- Mutating job endpoints (scan / dedupe), token-protected -------------
    # These run the real scan/dedupe engines in a background thread against the
    # read-write engine (init_db), so they need cfg for the target + SMB creds.
    # The browser polls GET /api/jobs/{id} for progress (see mediactl/jobs.py).
    #
    # The default manager persists its state to jobs.json next to the index, so
    # it lives on the same read-write volume as mediahub.db and survives a
    # restart: in-flight jobs are reloaded (marked interrupted) rather than lost.
    manager = manager or JobManager(state_file=db_path.with_name("jobs.json"))

    def _smb_creds() -> tuple[str, str]:
        """SMB creds for a job: env first (matches the CLI), then config."""
        user = os.getenv("MEDIACTL_SMB_USER") or (cfg.smb.username if cfg else "")
        password = os.getenv("MEDIACTL_SMB_PASS") or (cfg.smb.password if cfg else "")
        return user, password

    def _scan_worker(job, body: JobRequest) -> dict:
        """Run a scan in the worker thread; report progress to the job record."""

        def on_progress(n: int, name: str) -> None:
            job.report("scanning", n, name)

        result = run_scan(
            cfg,  # type: ignore[arg-type]
            ScanOptions(target=body.target, dry_run=body.dry_run),
            on_progress=on_progress,
        )
        return {
            "files_scanned": result.files_scanned,
            "files_updated": result.files_updated,
            "errors": result.errors,
            "dry_run": result.dry_run,
            "scan_id": result.scan_id,
        }

    def _dedupe_worker(job, body: JobRequest) -> dict:
        """Run dedupe in the worker thread; report progress to the job record."""

        def on_progress(stage: str, n: int) -> None:
            job.report(stage, n)

        user, password = _smb_creds()
        with get_session() as session:
            groups = run_dedupe(
                session, dry_run=body.dry_run, smb_username=user, smb_password=password,
                on_progress=on_progress,
            )
        return {
            "duplicate_groups": len(groups),
            "files_in_duplicates": sum(len(v) for v in groups.values()),
            "dry_run": body.dry_run,
        }

    @app.post("/api/jobs")
    def start_job(body: JobRequest, request: Request) -> dict:
        _require_token(request)
        if cfg is None:
            raise HTTPException(
                status_code=503, detail="No config loaded; scan/dedupe are unavailable."
            )
        if body.kind not in ("scan", "dedupe"):
            raise HTTPException(status_code=400, detail="kind must be 'scan' or 'dedupe'")
        worker = _scan_worker if body.kind == "scan" else _dedupe_worker

        try:
            job = manager.submit(body.kind, lambda j: worker(j, body))
        except JobAlreadyRunning as exc:
            raise HTTPException(status_code=409, detail=str(exc)) from exc

        return {"id": job.id, "kind": job.kind, "status": job.status}

    @app.get("/api/jobs")
    def list_jobs(limit: int = Query(20, ge=1, le=100)) -> dict:
        return {"items": [j.to_dict() for j in manager.list(limit=limit)]}

    @app.get("/api/jobs/{job_id}")
    def get_job(job_id: str) -> dict:
        job = manager.get(job_id)
        if job is None:
            raise HTTPException(status_code=404, detail="No such job")
        return job.to_dict()

    # --- Semantic knowledge base (read-only) + semantic-job scheduling --------
    # Knowledge browsing reuses the phase-04 read-only query layer (task 1) over
    # the per-app read-only engine, so it is safe alongside a concurrent writer.
    # The two mutating endpoints (create job / start run) follow the scan/dedupe
    # pattern: token-gated (fail-closed), cfg-gated, writing through the
    # module-global read-write engine.

    @app.get("/api/knowledge")
    def knowledge_list(
        limit: int = Query(50, ge=1, le=200),
        offset: int = Query(0, ge=0),
    ) -> dict:
        with session_scope() as session:
            items = semantic_query.list_knowledge_records(session, limit=limit, offset=offset)
        return {"items": items}

    @app.get("/api/knowledge/stats")
    def knowledge_stats() -> dict:
        with session_scope() as session:
            return semantic_query.knowledge_stats(session)

    @app.get("/api/knowledge/{knowledge_id}")
    def knowledge_detail(knowledge_id: str) -> dict:
        with session_scope() as session:
            record = semantic_query.get_knowledge_record(session, knowledge_id)
        if record is None:
            raise HTTPException(status_code=404, detail="No knowledge record with that id")
        return record

    @app.get("/api/knowledge/{knowledge_id}/related")
    def knowledge_related(knowledge_id: str) -> dict:
        with session_scope() as session:
            items = semantic_query.get_related_files(session, knowledge_id)
        return {"items": items}

    @app.get("/api/semantic-jobs")
    def semantic_jobs_list() -> dict:
        with session_scope() as session:
            jobs = session.exec(select(SemanticJob).order_by(SemanticJob.id)).all()
            runs = session.exec(
                select(SemanticJobRun).order_by(SemanticJobRun.id.desc())
            ).all()
        # Latest run per job (runs are id-ordered, so the first hit wins).
        latest: dict[int, SemanticJobRun] = {}
        for run in runs:
            latest.setdefault(run.job_id, run)
        items = []
        for job in jobs:
            item = {
                "id": job.id,
                "name": job.name,
                "trigger": job.trigger,
                "cron_expr": job.cron_expr,
                "provider": job.provider,
                "model_name": job.model_name,
                "batch_size": job.batch_size,
                "status": job.status,
                "created_at": job.created_at,
            }
            run = latest.get(job.id)  # type: ignore[arg-type]
            item["latest_run_status"] = run.status if run is not None else None
            items.append(item)
        return {"items": items}

    @app.get("/api/semantic-jobs/{job_id}/runs")
    def semantic_job_runs(job_id: int) -> dict:
        with session_scope() as session:
            job = session.get(SemanticJob, job_id)
            if job is None:
                raise HTTPException(status_code=404, detail="No semantic job with that id")
            runs = session.exec(
                select(SemanticJobRun)
                .where(SemanticJobRun.job_id == job_id)  # type: ignore[arg-type]
                .order_by(SemanticJobRun.id.desc())
            ).all()
        return {
            "items": [
                {
                    "id": r.id,
                    "status": r.status,
                    "started_at": r.started_at,
                    "completed_at": r.completed_at,
                    "files_total": r.files_total,
                    "files_done": r.files_done,
                    "error": r.error,
                }
                for r in runs
            ]
        }

    @app.post("/api/semantic-jobs")
    def create_semantic_job(body: SemanticJobCreate, request: Request) -> dict:
        _require_token(request)
        if cfg is None:
            raise HTTPException(
                status_code=503, detail="No config loaded; semantic jobs are unavailable."
            )
        with get_session() as session:
            try:
                job = semantic_jobs.create_job(
                    session, body.name, filters=body.filters, trigger=body.trigger,
                    cron_expr=body.cron_expr,
                )
            except IntegrityError:
                raise HTTPException(
                    status_code=409, detail=f"A semantic job named {body.name!r} already exists."
                ) from None
            return {"id": job.id, "name": job.name, "status": job.status}

    @app.post("/api/semantic-jobs/{job_id}/run")
    def run_semantic_job(job_id: int, request: Request) -> dict:
        _require_token(request)
        if cfg is None:
            raise HTTPException(
                status_code=503, detail="No config loaded; semantic jobs are unavailable."
            )
        with get_session() as session:
            job = session.get(SemanticJob, job_id)
            if job is None:
                raise HTTPException(status_code=404, detail="No semantic job with that id")
            try:
                run = semantic_jobs.start_run(session, job)
            except SemanticJobAlreadyRunning as exc:
                raise HTTPException(status_code=409, detail=str(exc)) from exc
            run_id = run.id
            status = run.status

        # The run row is committed above, so the worker (fresh session) sees it.
        threading.Thread(
            target=_semantic_run_worker, args=(job_id, run_id), daemon=True
        ).start()
        return {"run_id": run_id, "status": status}

    # Serve the built frontend (web/dist) from the same port as the API. The SPA
    # uses hash routing, so a plain static mount is enough: "/" serves index.html
    # and every route lives under "/#/...". API routes above take precedence over
    # the mount because they are registered first. When the frontend hasn't been
    # built, fall back to a plain-text pointer so "/" isn't a dead end.
    web_root = _web_root()
    if web_root is not None:
        app.mount("/", StaticFiles(directory=web_root, html=True), name="static")
    else:

        @app.get("/")
        def index() -> Response:  # pragma: no cover - exercised only without a build
            return Response(
                "MediaHub API is running. Build the frontend to serve the dashboard here:\n"
                "    cd web && npm install && npm run build\n",
                media_type="text/plain",
            )

    return app


def create_app_from_config(config_path: Path) -> FastAPI:
    """Build the app from a config.yaml (resolves db_path + validates).

    The configured SMB host is passed as the content-streaming allowlist so
    remote previews only ever reach the NAS the user configured.
    """
    from mediactl.config import load_config

    cfg = load_config(config_path)
    return create_app(
        cfg.db_path, allowed_smb_host=cfg.smb.host or None, cfg=cfg
    )


def build_config_from_env() -> "Config | None":
    """Assemble a Config from environment variables for the container entrypoint.

    This is deliberately independent of config.yaml so a Docker deployment needs
    no file on disk — everything comes from the environment (see docker-compose.yml).

    Source resolution mirrors Config.use_smb: an SMB host wins over a local path.
    Returns None when neither is configured, which puts the app in read-only mode
    (the dashboard still serves; scan/dedupe jobs return 503).

    Env vars:
        MEDIACTL_DB_PATH      index path (default /data/mediahub.db)
        MEDIAHUB_SMB_HOST     NAS host; sets use_smb when non-empty
        MEDIAHUB_SMB_SHARE    SMB share name
        MEDIACTL_SMB_USER     SMB username (also read by the job workers)
        MEDIACTL_SMB_PASS     SMB password (also read by the job workers)
        MEDIAHUB_LOCAL_PATH   local media dir; used when no SMB host is set
    """
    from mediactl.config import Config, DatabaseConfig, LocalConfig, SMBConfig

    db_path = os.getenv("MEDIACTL_DB_PATH", "/data/mediahub.db")
    smb_host = os.getenv("MEDIAHUB_SMB_HOST", "").strip()
    local_path = os.getenv("MEDIAHUB_LOCAL_PATH", "").strip()

    if not smb_host and not local_path:
        return None  # read-only deployment; no scan target

    smb = SMBConfig(
        host=smb_host,
        share=os.getenv("MEDIAHUB_SMB_SHARE", "").strip(),
        username=os.getenv("MEDIACTL_SMB_USER", ""),
        password=os.getenv("MEDIACTL_SMB_PASS", ""),
    )
    local = LocalConfig(path=local_path)
    return Config(smb=smb, local=local, database=DatabaseConfig(path=db_path))


def main() -> None:
    """Container entrypoint: serve the dashboard + API from environment config.

    Unlike `mediactl serve` (which requires a config.yaml and an existing index),
    this builds its Config from env vars and lets init_db() create the index on a
    first-ever scan, so an empty bind-mounted volume works out of the box.
    """
    import uvicorn

    from mediactl.logging_setup import setup_logging

    log_level = os.getenv("MEDIAHUB_LOG_LEVEL", "INFO")
    setup_logging(log_level)

    cfg = build_config_from_env()
    db_path = Path(os.getenv("MEDIACTL_DB_PATH", "/data/mediahub.db"))

    # Always initialise the index so an empty bind-mounted volume works on first
    # run: init_db() creates the file + schema (idempotent), which lets the
    # read-only engine below open it and a first-ever web-triggered scan write to
    # it. create_app() re-calls init_db() when cfg is present — harmless, since
    # it only creates missing tables/columns. Thread the embedding dimension so
    # vec_knowledge is created in production (only when semantic is enabled).
    dimension = cfg.semantic.embedding_dimension if (cfg and cfg.semantic.enabled) else None
    init_db(db_path, embedding_dimension=dimension)

    app = create_app(db_path, allowed_smb_host=(cfg.smb.host or None) if cfg else None, cfg=cfg)

    host = os.getenv("MEDIAHUB_HOST", "0.0.0.0")
    port = int(os.getenv("MEDIAHUB_PORT", "8000"))
    log.info(
        "webapp.entrypoint",
        db_path=str(db_path),
        source="smb" if (cfg and cfg.use_smb) else ("local" if cfg else "read-only"),
        host=host,
        port=port,
    )
    uvicorn.run(app, host=host, port=port)


if __name__ == "__main__":  # pragma: no cover
    main()
