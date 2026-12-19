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

Commands:
    scan        Scan SMB share or local path
    dedupe      Detect duplicate files
    generate-moc Generate Obsidian MOC files
    generate-sidecars Generate Artifact sidecar files for knowledge-graph tools (e.g. Graphify)
    stats       Show index statistics
    find        Search indexed files by keyword
    backup      Incrementally back up a local folder to a local/SMB destination
    knowledge   Semantic Knowledge Engine (run / status / list)
"""
from __future__ import annotations

import os
from datetime import UTC, datetime
from pathlib import Path

import structlog
import typer
from rich.console import Console
from rich.progress import BarColumn, Progress, SpinnerColumn, TaskProgressColumn, TextColumn
from rich.table import Table

from mediactl import __version__

app = typer.Typer(
    name="mediahub CLI",
    help="Local-first media indexing and deduplication CLI.",
    no_args_is_help=True,
)

_LICENSE_TEXT = (
    "MediaHub CLI - Copyright (C) 2026  Dario Palladino\n"
    "This program comes with ABSOLUTELY NO WARRANTY; see LICENSE for details.\n"
    "This is free software, and you are welcome to redistribute it\n"
    "under certain conditions. See LICENSE for details."
)
console = Console()
log = structlog.get_logger()

DEFAULT_CONFIG = Path("config.yaml")


def _now() -> str:
    return datetime.now(tz=UTC).isoformat()


def _load_config_or_exit(config_path: Path):
    from mediactl.config import ConfigError, load_config

    try:
        return load_config(config_path)
    except ConfigError as exc:
        console.print(f"[red]Config error:[/red] {exc}")
        raise typer.Exit(1)


def _init_db_from_config(cfg) -> None:
    from mediactl.db.session import init_db

    # Thread the embedding dimension into init_db so the vec_knowledge table is
    # created in production, not only in tests. Only when semantic is enabled: a
    # non-semantic deployment must neither require sqlite-vec nor create the table.
    dimension = cfg.semantic.embedding_dimension if cfg.semantic.enabled else None
    init_db(cfg.db_path, embedding_dimension=dimension)


def _reconcile_semantic() -> None:
    """Recover semantic state left by a prior crash on the CLI's own surface.

    A run killed mid-flight (SIGKILL, an older build without crash handling) can
    leave a run stuck 'running' and assets stuck 'processing'. Reconciling before
    starting a new run clears that state so `start_run` does not spuriously raise
    SemanticJobAlreadyRunning. Mirrors the webapp lifespan reconcile; idempotent,
    a no-op when nothing is stuck.
    """
    from mediactl.db.session import get_session
    from mediactl.semantic.jobs import reconcile_after_restart

    with get_session() as session:
        reconcile_after_restart(session)


def _resolve_smb_credentials(
    cli_username: str | None,
    cli_password: str | None,
    cfg,
) -> tuple[str, str]:
    """Resolve SMB credentials from CLI > environment > config."""
    user = cli_username
    if user is None:
        user = os.getenv("MEDIACTL_SMB_USER")
    if not user:
        user = cfg.smb.username

    password = cli_password
    if password is None:
        password = os.getenv("MEDIACTL_SMB_PASS")
    if not password:
        password = cfg.smb.password

    return user or "", password or ""


@app.command()
def scan(
    target: str | None = typer.Argument(None, help="SMB URI (smb://host/share) or local path. Overrides config."),
    config: Path = typer.Option(DEFAULT_CONFIG, "--config", "-c", help="Path to config.yaml"),
    username: str | None = typer.Option(None, "--username", "-u", help="SMB username"),
    password: str | None = typer.Option(None, "--password", "-p", help="SMB password"),
    resume: bool = typer.Option(False, "--resume", help="Skip files already indexed"),
    dry_run: bool = typer.Option(False, "--dry-run", help="Scan without writing to DB"),
    exclude: list[str] | None = typer.Option(None, "--exclude", help="Glob patterns to exclude"),
    workers: int = typer.Option(0, "--workers", "-w", help="Worker threads (0 = use config value)"),
    extract_metadata: bool = typer.Option(True, "--metadata/--no-metadata", help="Extract file metadata"),
    log_level: str = typer.Option("INFO", "--log-level", help="Log level"),
) -> None:
    """Scan a media source (SMB share or local path) and index all files."""
    from mediactl.logging_setup import setup_logging

    setup_logging(log_level)

    cfg = _load_config_or_exit(config)
    _init_db_from_config(cfg)

    from mediactl.scan import ScanOptions, run_scan

    smb_user, smb_pass = _resolve_smb_credentials(username, password, cfg)
    opts = ScanOptions(
        target=target,
        resume=resume,
        dry_run=dry_run,
        exclude=list(exclude or []),
        workers=workers,
        extract_metadata=extract_metadata,
        smb_username=smb_user or None,
        smb_password=smb_pass or None,
    )

    with Progress(
        SpinnerColumn(),
        TextColumn("[progress.description]{task.description}"),
        BarColumn(),
        TaskProgressColumn(),
        console=console,
        transient=True,
    ) as progress:
        task = progress.add_task("Scanning...", total=None)

        def on_progress(n: int, name: str) -> None:
            progress.update(task, description=f"Scanning ({n}): {name}")

        try:
            result = run_scan(cfg, opts, on_progress=on_progress)
        except ValueError as exc:
            console.print(f"[red]{exc}[/red]")
            raise typer.Exit(1)

    console.print("\n[green]Scan complete.[/green]")
    console.print(f"  Files scanned: {result.files_scanned}")
    console.print(f"  Files updated: {result.files_updated}")
    console.print(f"  Errors: {result.errors}")
    if result.dry_run:
        console.print("  [yellow](dry-run: no changes written)[/yellow]")


@app.command()
def dedupe(
    config: Path = typer.Option(DEFAULT_CONFIG, "--config", "-c"),
    dry_run: bool = typer.Option(False, "--dry-run", help="Detect duplicates without marking them"),
    username: str | None = typer.Option(None, "--username", "-u", help="SMB username (for remote-indexed files)"),
    password: str | None = typer.Option(None, "--password", "-p", help="SMB password (for remote-indexed files)"),
    log_level: str = typer.Option("INFO", "--log-level"),
) -> None:
    """Detect and mark duplicate files by content hash (SHA256)."""
    from mediactl.logging_setup import setup_logging

    setup_logging(log_level)
    cfg = _load_config_or_exit(config)
    _init_db_from_config(cfg)

    from sqlmodel import select

    from mediactl.db.models import PATH_TYPE_REMOTE, File
    from mediactl.db.session import get_session
    from mediactl.dedupe import compute_missing_hashes, run_dedupe

    with get_session() as session:
        has_remote = (
            session.exec(select(File.id).where(File.path_type == PATH_TYPE_REMOTE).limit(1)).first()
            is not None
        )

        smb_user, smb_pass = "", ""
        if has_remote:
            smb_user, smb_pass = _resolve_smb_credentials(username, password, cfg)
            if not smb_user or not smb_pass:
                console.print("[red]SMB credentials are required to dedupe indexed remote files.[/red]")
                console.print(
                    "Provide --username/--password, set MEDIACTL_SMB_USER/MEDIACTL_SMB_PASS, "
                    "or configure smb.username/smb.password in config.yaml"
                )
                raise typer.Exit(1)

        console.print("[cyan]Computing missing hashes...[/cyan]")
        hashed = compute_missing_hashes(session, dry_run=dry_run)
        console.print(f"  Hashed: {hashed} files")

        console.print("[cyan]Running duplicate detection...[/cyan]")
        groups = run_dedupe(session, dry_run=dry_run, smb_username=smb_user, smb_password=smb_pass)

    if not groups:
        console.print("[green]No duplicates found.[/green]")
        return

    console.print(f"\n[yellow]Duplicate groups found: {len(groups)}[/yellow]")
    table = Table(title="Duplicate Groups", show_header=True)
    table.add_column("SHA256 (prefix)", style="dim")
    table.add_column("Count", justify="right")

    for sha256, ids in sorted(groups.items(), key=lambda x: -len(x[1]))[:20]:
        table.add_row(sha256[:16] + "...", str(len(ids)))

    console.print(table)
    if dry_run:
        console.print("[yellow](dry-run: no changes written)[/yellow]")


@app.command(name="generate-moc")
def generate_moc(
    config: Path = typer.Option(DEFAULT_CONFIG, "--config", "-c"),
    output_dir: Path | None = typer.Option(None, "--output-dir", "-o", help="Override MOC output directory"),
    dry_run: bool = typer.Option(False, "--dry-run"),
    log_level: str = typer.Option("INFO", "--log-level"),
) -> None:
    """Generate Obsidian-compatible MOC markdown files."""
    from mediactl.logging_setup import setup_logging

    setup_logging(log_level)
    cfg = _load_config_or_exit(config)
    _init_db_from_config(cfg)

    out = output_dir or cfg.moc_output_path
    if not out:
        console.print("[red]moc.output_dir not configured.[/red]")
        raise typer.Exit(1)

    from mediactl.db.session import get_session
    from mediactl.moc import generate_mocs

    with get_session() as session:
        count = generate_mocs(session, out, dry_run=dry_run)

    console.print(f"[green]MOC generation complete.[/green] Files written: {count}")
    if dry_run:
        console.print("[yellow](dry-run: no files written)[/yellow]")


@app.command(name="generate-sidecars")
def generate_sidecars_cmd(
    config: Path = typer.Option(DEFAULT_CONFIG, "--config", "-c"),
    output_dir: Path | None = typer.Option(None, "--output-dir", "-o", help="Override sidecars output directory"),
    force: bool = typer.Option(
        False, "--force", help="Overwrite sidecars that already exist (default: skip them, since a harness "
        "may have enriched them by hand since they were created)."
    ),
    dry_run: bool = typer.Option(False, "--dry-run"),
    log_level: str = typer.Option("INFO", "--log-level"),
) -> None:
    """Generate Artifact-sidecar Markdown files for knowledge-graph tools (e.g. Graphify).

    One sidecar per indexed file, containing only the deterministic facts mediactl
    knows (path, hash, timestamps, MOC membership, duplicate status). Topics,
    entities, and summaries are intentionally left blank for later enrichment.

    Requires sidecars.enabled: true and sidecars.output_dir in config.yaml.
    """
    from mediactl.logging_setup import setup_logging

    setup_logging(log_level)

    from mediactl.config import ConfigError

    cfg = _load_config_or_exit(config)
    try:
        cfg.validate_sidecars()
    except ConfigError as exc:
        console.print(f"[red]Sidecars error:[/red] {exc}")
        raise typer.Exit(1)

    _init_db_from_config(cfg)

    out = output_dir or cfg.sidecars_output_path

    from mediactl.db.session import get_session
    from mediactl.sidecars import generate_sidecars

    with get_session() as session:
        result = generate_sidecars(session, out, force=force, dry_run=dry_run)

    console.print("\n[green]Sidecar generation complete.[/green]")
    console.print(f"  Total indexed files: {result.total}")
    console.print(f"  Sidecars created: {result.created}")
    console.print(f"  Skipped (already exist): {result.skipped_existing}")
    if dry_run:
        console.print("  [yellow](dry-run: no files written)[/yellow]")


@app.command()
def stats(
    config: Path = typer.Option(DEFAULT_CONFIG, "--config", "-c"),
    log_level: str = typer.Option("INFO", "--log-level"),
) -> None:
    """Show index statistics."""
    from mediactl.logging_setup import setup_logging

    setup_logging(log_level)
    cfg = _load_config_or_exit(config)
    _init_db_from_config(cfg)

    from sqlmodel import select

    from mediactl.db.models import Scan
    from mediactl.db.session import get_session
    from mediactl.query import get_stats

    with get_session() as session:
        idx = get_stats(session)
        scans = session.exec(select(Scan).order_by(Scan.started_at.desc()).limit(5)).all()  # type: ignore[attr-defined]

    def _fmt(n: int) -> str:
        for unit in ("B", "KB", "MB", "GB", "TB"):
            if n < 1024:
                return f"{n:.1f} {unit}"
            n //= 1024
        return f"{n} PB"

    console.print("\n[bold]MediaHub Index Stats[/bold]")
    console.print(f"  Database: {cfg.db_path}")
    console.print(f"  Total files: {idx.total_files}")
    console.print(f"  Total storage: {_fmt(idx.total_size_bytes)}")
    console.print(f"  Duplicates: {idx.duplicate_files} ({_fmt(idx.duplicate_size_bytes)} recoverable)")
    console.print("\n  [bold]Top extensions:[/bold]")
    for ext, cnt in sorted(idx.by_extension.items(), key=lambda x: -x[1])[:10]:
        console.print(f"    .{ext}: {cnt}")

    if scans:
        console.print("\n  [bold]Recent scans:[/bold]")
        for s in scans:
            status = "✓" if s.completed_at else "⟳"
            console.print(f"    {status} {s.started_at[:19]} — {s.files_scanned} files, {s.errors_count} errors")


@app.command(name="find")
def find_files(
    query: str = typer.Argument(..., help="Search term"),
    config: Path = typer.Option(DEFAULT_CONFIG, "--config", "-c"),
    limit: int = typer.Option(50, "--limit", "-n"),
    log_level: str = typer.Option("INFO", "--log-level"),
) -> None:
    """Search indexed files by filename or path."""
    from mediactl.logging_setup import setup_logging

    setup_logging(log_level)
    cfg = _load_config_or_exit(config)
    _init_db_from_config(cfg)

    from mediactl.db.session import get_session
    from mediactl.query import find_files

    with get_session() as session:
        results = find_files(session, query, limit=limit)

    if not results:
        console.print(f"[yellow]No files found matching:[/yellow] {query!r}")
        return

    console.print(f"\n[green]{len(results)} result(s) for:[/green] {query!r}\n")
    table = Table(show_header=True)
    table.add_column("Filename")
    table.add_column("Ext", width=6)
    table.add_column("Size")
    table.add_column("Dup", width=5)
    table.add_column("Path", overflow="fold")

    def _fmt_size(n: int | None) -> str:
        if n is None:
            return "-"
        for unit in ("B", "KB", "MB", "GB"):
            if n < 1024:
                return f"{n:.0f}{unit}"
            n //= 1024
        return f"{n}GB"

    for f in results:
        table.add_row(
            f.filename,
            f.extension or "",
            _fmt_size(f.size_bytes),
            "Y" if f.is_duplicate else "",
            f.path,
        )
    console.print(table)


@app.command()
def backup(
    source: str | None = typer.Argument(None, help="Local path to back up. Overrides config."),
    config: Path = typer.Option(DEFAULT_CONFIG, "--config", "-c", help="Path to config.yaml"),
    destination: str | None = typer.Option(
        None, "--destination", "-d", help="Local/mounted path or smb://host/share[/path]. Overrides config."
    ),
    username: str | None = typer.Option(None, "--username", "-u", help="SMB destination username"),
    password: str | None = typer.Option(None, "--password", "-p", help="SMB destination password"),
    dry_run: bool = typer.Option(False, "--dry-run", help="Report what would be copied without writing"),
    exclude: list[str] | None = typer.Option(None, "--exclude", help="Glob patterns to exclude"),
    log_level: str = typer.Option("INFO", "--log-level", help="Log level"),
) -> None:
    """Incrementally back up a local folder to a local/mounted or SMB destination.

    Only files whose content has changed since the last sync are copied.
    Disabled unless backup.enabled: true is set in config.yaml.
    """
    from mediactl.logging_setup import setup_logging

    setup_logging(log_level)

    from mediactl.config import ConfigError

    cfg = _load_config_or_exit(config)
    try:
        cfg.validate_backup()
    except ConfigError as exc:
        console.print(f"[red]Backup error:[/red] {exc}")
        raise typer.Exit(1)

    effective_source = source or cfg.backup.source or cfg.local.path
    effective_destination = destination or cfg.backup.destination
    effective_exclude = list(exclude or []) + cfg.backup.exclude

    console.print(f"[green]Backing up:[/green] {effective_source} -> {effective_destination}")
    console.print(f"  dry_run={dry_run}")

    from mediactl.backup.base import BaseBackupTarget

    target: BaseBackupTarget
    if effective_destination.lower().startswith("smb://"):
        from mediactl.backup.smb import SMBBackupTarget

        smb_user = username or os.getenv("MEDIACTL_SMB_USER") or cfg.backup.username
        smb_pass = password or os.getenv("MEDIACTL_SMB_PASS") or cfg.backup.password
        if not smb_user or not smb_pass:
            console.print("[red]SMB credentials are required for SMB backup destinations.[/red]")
            console.print(
                "Provide --username/--password, set MEDIACTL_SMB_USER/MEDIACTL_SMB_PASS, "
                "or configure backup.username/backup.password in config.yaml"
            )
            raise typer.Exit(1)
        target = SMBBackupTarget(destination=effective_destination, username=smb_user, password=smb_pass)
    else:
        from mediactl.backup.local import LocalBackupTarget

        target = LocalBackupTarget(destination=effective_destination)

    from mediactl.backup.engine import BackupEngine

    try:
        engine = BackupEngine(
            source=effective_source,
            target=target,
            state_file=cfg.backup_state_path,
            exclude_patterns=effective_exclude,
            dry_run=dry_run,
        )
    except ValueError as exc:
        console.print(f"[red]{exc}[/red]")
        raise typer.Exit(1)

    with Progress(
        SpinnerColumn(),
        TextColumn("[progress.description]{task.description}"),
        console=console,
        transient=True,
    ) as progress:
        task = progress.add_task("Backing up...", total=None)
        result = engine.run(on_file=lambda rel: progress.update(task, description=f"Backing up: {rel}"))

    console.print("\n[green]Backup complete.[/green]")
    console.print(f"  Files scanned: {result.files_scanned}")
    console.print(f"  Files copied: {result.files_copied}")
    console.print(f"  Files unchanged: {result.files_unchanged}")
    console.print(f"  Errors: {result.errors}")
    if dry_run:
        console.print("  [yellow](dry-run: no files written, no state saved)[/yellow]")



@app.command()
def init_db(
    config: Path = typer.Option(DEFAULT_CONFIG, "--config", "-c"),
    log_level: str = typer.Option("INFO", "--log-level"),
) -> None:
    """Initialize the database schema."""
    from mediactl.logging_setup import setup_logging

    setup_logging(log_level)
    cfg = _load_config_or_exit(config)
    _init_db_from_config(cfg)
    console.print(f"[green]Database initialized at:[/green] {cfg.db_path}")


@app.command()
def serve(
    config: Path = typer.Option(DEFAULT_CONFIG, "--config", "-c"),
    host: str = typer.Option("127.0.0.1", "--host"),
    port: int = typer.Option(8000, "--port"),
    reload: bool = typer.Option(False, "--reload", help="Auto-reload on code changes (dev)"),
    log_level: str = typer.Option("INFO", "--log-level"),
) -> None:
    """Run the MediaHub dashboard API (FastAPI).

    Serves stats, a searchable/filterable file table, the activity feed, and
    file-content streaming for previews. Point a browser at the web/ frontend
    (Vite dev server proxies /api here) or hit the OpenAPI docs at /docs.
    """
    from mediactl.logging_setup import setup_logging

    setup_logging(log_level)
    cfg = _load_config_or_exit(config)

    if not cfg.db_path.exists():
        console.print(f"[red]Index not found at {cfg.db_path}. Run `mediactl scan` first.[/red]")
        raise typer.Exit(1)

    import uvicorn

    from mediactl.webapp import _web_root, create_app_from_config

    app = create_app_from_config(config)
    console.print(f"[green]MediaHub API[/green] on http://{host}:{port}  (docs at /docs)")
    console.print(f"  index: {cfg.db_path}")
    if _web_root() is not None:
        console.print(f"  dashboard UI served at http://{host}:{port}/")
    else:
        console.print("  [yellow]Dashboard UI not built — / shows a pointer. Build it with:[/yellow]")
        console.print("      cd web && npm install && npm run build")
    if cfg.smb.host:
        console.print(f"  SMB previews allowed for host: {cfg.smb.host}")
    else:
        console.print("  [yellow]No SMB host configured — remote file previews will be refused.[/yellow]")
    uvicorn.run(app, host=host, port=port, reload=reload)


# --------------------------------------------------------------------------- #
# knowledge sub-app: Semantic Knowledge Engine (run / status / list)          #
# --------------------------------------------------------------------------- #

knowledge_app = typer.Typer(
    name="knowledge",
    help="Semantic Knowledge Engine: process media into knowledge records.",
    no_args_is_help=True,
)


def _build_filters(extensions: str | None, dirs: str | None) -> dict | None:
    """Build a pipeline filters dict from comma-separated CLI flags.

    Returns None when no filter is given (process everything eligible).
    """
    filters: dict = {}
    if extensions:
        exts = [e.strip().lstrip(".") for e in extensions.split(",") if e.strip()]
        if exts:
            filters["extensions"] = exts
    if dirs:
        directories = [d.strip() for d in dirs.split(",") if d.strip()]
        if directories:
            filters["directories"] = directories
    return filters or None


@knowledge_app.command(name="run")
def knowledge_run(
    job: str = typer.Option("manual", "--job", help="Job name (created if absent)"),
    extensions: str | None = typer.Option(None, "--extensions", help="Comma-separated extensions (e.g. txt,pdf)"),
    dirs: str | None = typer.Option(None, "--dirs", help="Comma-separated directory prefixes"),
    config: Path = typer.Option(DEFAULT_CONFIG, "--config", "-c"),
) -> None:
    """Run the semantic pipeline over eligible files and persist knowledge records."""
    import json

    from mediactl.config import ConfigError

    cfg = _load_config_or_exit(config)
    _init_db_from_config(cfg)
    # Recover any state a prior crashed run left behind before we start our own.
    _reconcile_semantic()

    from sqlmodel import select

    from mediactl.db.session import get_session
    from mediactl.semantic import pipeline as _pipeline_mod
    from mediactl.semantic.jobs import (
        SemanticJobAlreadyRunning,
        create_job,
        finish_run,
        start_run,
    )
    from mediactl.semantic.models import SemanticJob, SemanticJobRun

    # Build providers: honour the pipeline test seam first (so tests can inject
    # fakes without a real AI server), else build from config (production path).
    providers = _pipeline_mod._providers_override
    if providers is None:
        from mediactl.semantic.providers import build_providers

        try:
            providers = build_providers(cfg)
        except ConfigError as exc:
            console.print(f"[red]Semantic error:[/red] {exc}")
            raise typer.Exit(1)

    filters = _build_filters(extensions, dirs)
    # Track whether the user actually supplied a scope flag. A bare run must keep
    # the job's saved filters (run_pipeline reads them from the DB); only an
    # explicit --extensions/--dirs refreshes the job's scope.
    flags_passed = extensions is not None or dirs is not None

    with get_session() as session:
        existing = session.exec(select(SemanticJob).where(SemanticJob.name == job)).first()
        if existing is None:
            created = create_job(session, name=job, filters=filters)
        elif flags_passed:
            # Refresh the job's saved scope for this explicit invocation.
            created = existing
            created.filters_json = json.dumps(filters) if filters else None
            session.add(created)
            session.commit()
        else:
            # Bare run on an existing job: leave its saved filters untouched so
            # the run uses the job's persisted scope, not everything eligible.
            created = existing
        job_id = created.id  # capture before the session closes

    with get_session() as session:
        j = session.get(SemanticJob, job_id)
        try:
            run = start_run(session, j)
        except SemanticJobAlreadyRunning as exc:
            console.print(f"[red]{exc}[/red]")
            raise typer.Exit(1)
        run_id = run.id  # capture before the session closes

    try:
        result = _pipeline_mod.run_pipeline(get_session, providers, job_id=job_id)
    except Exception as exc:  # noqa: BLE001 - any pipeline failure must not leave the run stuck
        # Mark the run interrupted so the next `knowledge run` can start cleanly,
        # then re-raise so the user sees the real error and a non-zero exit.
        with get_session() as session:
            run = session.get(SemanticJobRun, run_id)
            finish_run(session, run, "interrupted", error=str(exc))
        raise

    # Derive the run's terminal status: all-failed -> failed, else completed.
    total = result["processed"] + result["skipped"] + result["failed"]
    status = "failed" if (total > 0 and result["processed"] == 0 and result["skipped"] == 0) else "completed"
    with get_session() as session:
        run = session.get(SemanticJobRun, run_id)
        finish_run(session, run, status)

    console.print(f"[green]Knowledge run complete.[/green] (job: {job})")
    console.print(f"  Processed: {result['processed']}")
    console.print(f"  Skipped:   {result['skipped']}")
    console.print(f"  Failed:    {result['failed']}")


@knowledge_app.command(name="status")
def knowledge_status(
    config: Path = typer.Option(DEFAULT_CONFIG, "--config", "-c"),
) -> None:
    """Show current semantic job/run state and asset-state counts."""
    cfg = _load_config_or_exit(config)
    _init_db_from_config(cfg)

    from sqlalchemy import func
    from sqlmodel import select

    from mediactl.db.session import get_session
    from mediactl.semantic.models import SemanticAssetState, SemanticJob, SemanticJobRun

    with get_session() as session:
        jobs = session.exec(select(SemanticJob).order_by(SemanticJob.name)).all()
        job_rows = []
        for j in jobs:
            last_run = session.exec(
                select(SemanticJobRun)
                .where(SemanticJobRun.job_id == j.id)
                .order_by(SemanticJobRun.started_at.desc())  # type: ignore[attr-defined]
                .limit(1)
            ).first()
            job_rows.append((j, last_run))

        state_counts = session.exec(
            select(SemanticAssetState.status, func.count())
            .group_by(SemanticAssetState.status)
        ).all()

    console.print("\n[bold]Semantic Knowledge Status[/bold]")
    if not job_rows:
        console.print("  No semantic jobs yet. Run `mediactl knowledge run` to create one.")
    for j, last_run in job_rows:
        if last_run is None:
            console.print(f"  Job '{j.name}' ({j.trigger}): no runs yet")
        else:
            started = (last_run.started_at or "")[:19]
            console.print(
                f"  Job '{j.name}' ({j.trigger}): last run {last_run.status} at {started}"
            )

    if state_counts:
        console.print("\n  [bold]Asset states:[/bold]")
        for state, count in sorted(state_counts):
            console.print(f"    {state}: {count}")


@knowledge_app.command(name="list")
def knowledge_list(
    limit: int = typer.Option(20, "--limit", "-n", help="Max records to list"),
    config: Path = typer.Option(DEFAULT_CONFIG, "--config", "-c"),
) -> None:
    """List recent knowledge records (id, title, status, created)."""
    cfg = _load_config_or_exit(config)
    _init_db_from_config(cfg)

    from sqlmodel import select

    from mediactl.db.session import get_session
    from mediactl.semantic.models import KnowledgeRecord

    with get_session() as session:
        records = session.exec(
            select(KnowledgeRecord)
            .order_by(KnowledgeRecord.processed_at.desc())  # type: ignore[attr-defined]
            .limit(limit)
        ).all()

    if not records:
        console.print("[yellow]No knowledge records yet.[/yellow]")
        return

    table = Table(show_header=True)
    table.add_column("ID", style="dim")
    table.add_column("Title")
    table.add_column("Status", width=8)
    table.add_column("Created", style="dim")

    for r in records:
        title = r.title or "(untitled)"
        table.add_row(str(r.id), title, r.status, (r.processed_at or "")[:19])
    console.print(f"\n[green]{len(records)} knowledge record(s)[/green]\n")
    console.print(table)


app.add_typer(knowledge_app, name="knowledge")


@app.callback(invoke_without_command=True)
def version_callback(
    version: bool = typer.Option(False, "--version", "-V", is_eager=True),
    license: bool = typer.Option(False, "--license", is_eager=True, help="Show license and exit."),
    ctx: typer.Context = typer.Option(None, hidden=True),  # type: ignore[assignment]
) -> None:
    if version:
        console.print(f"mediactl {__version__}")
        raise typer.Exit()
    if license:
        console.print(_LICENSE_TEXT)
        raise typer.Exit()


def main() -> None:
    """CLI entry point."""
    console.print(_LICENSE_TEXT)
    app()


if __name__ == "__main__":
    main()
