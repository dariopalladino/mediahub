# MediaHub CLI (mediactl)

Local-first media hub: build a database of your media server, find any file
with keyword **and semantic** search, detect duplicates, back up folders, and
generate Obsidian-compatible Maps of Content (MOCs) — plus a web dashboard and
an MCP server so agents can query the index during a conversation.

## What it does

**Indexing & deduplication**
- Recursively scans SMB network shares or local directories
- Indexes all files into a local SQLite database (incremental — skips unchanged files on rescan)
- Detects duplicate files by content hash (SHA256), independent of filename
- Extracts metadata: EXIF (images), ffprobe (video), mutagen (audio), PyMuPDF/python-docx (documents)
- Incrementally backs up a local folder to a local or SMB destination — only changed files are copied

**Knowledge outputs (derived from the index, never a second database)**
- Obsidian-compatible Maps of Content (MOCs) with `[[wikilinks]]`
- Artifact-sidecar Markdown files for knowledge-graph tools (e.g. Graphify)

**Semantic Knowledge Engine** (optional, disabled by default)
- Analyses indexed media with a local LLM/vision/embedding server (Ollama or any OpenAI-compatible endpoint) into knowledge records: title, summary, topics, entities
- Embeds every record (sqlite-vec) for semantic search — "find that vacation photo" without knowing the filename
- Builds a knowledge graph: entity resolution, LLM-proposed relationships (validated against retrieved candidates), cross-record discovery sweeps
- Collection-level intelligence: automatic clustering, relationship refinement (LLM confirm/reject), staleness sync and per-cluster insight synthesis
- All sweeps are bounded (no exhaustive pairwise), idempotent, and DB-only — they never touch files

**Surfaces**
- CLI (`mediactl`) for scanning, deduping, backups, MOC/sidecar generation, and driving the semantic engine
- Web dashboard (`mediactl serve`): overview KPIs, searchable file table with in-browser previews (image/video/audio/PDF), activity feed, knowledge browser, and token-gated operations (trigger scans/dedupes, delete files)
- MCP server (`mediahub-mcp`) exposing the index and knowledge base as read-only tools for agentic coding harnesses like Claude Code

**Safety posture**: the index is read-mostly — scans and dedupe never modify or delete source files. Destructive operations (web-triggered file deletion) are bearer-token protected, and the MCP server opens the database read-only (`mode=ro`), enforced by SQLite itself.

## Requirements

- Python 3.12+
- macOS or Linux
- `uv` (installed automatically — see Setup)
- `ffprobe` (optional, for video metadata): `brew install ffmpeg`
- For the Semantic Knowledge Engine: an OpenAI-compatible server (e.g. Ollama) with a text model, an embedding model, and optionally vision/transcription models

## Setup

```bash
# From project root
curl -LsSf https://astral.sh/uv/install.sh | sh
export PATH="$HOME/.local/bin:$PATH"

cd app/
uv sync
```

After sync, the `mediactl` CLI is available at `app/.venv/bin/mediactl`.

To use globally:

```bash
uv tool install --editable app/
```

## Configuration

Copy `app/config.yaml.example` to `app/config.yaml` and edit:

```yaml
smb:
  host: media-server     # set to scan SMB share; leave empty for local
  share: archive

local:
  path: /home/user/Documents  # used when smb.host is empty

scanner:
  workers: 8
  exclude:
    - "*.tmp"
    - ".DS_Store"
    - "Thumbs.db"
  max_depth: -1            # -1 = unlimited

database:
  path: ./mediahub.db

moc:
  output_dir: ./vault      # required

backup:
  enabled: false           # independent module; disabled by default
  source: ""               # local dir to back up; falls back to local.path
  destination: ""          # local/mounted path OR smb://host/share[/path]
  exclude: []
  state_file: ./backup_state.json

sidecars:
  enabled: false           # independent module; disabled by default
  output_dir: ""

semantic:
  enabled: false           # independent module; disabled by default
  base_url: http://localhost:11434   # Ollama or any OpenAI-compatible endpoint
  api_key: ""              # required for all semantic providers
  ca_bundle: ""            # optional PEM/CA bundle path for HTTPS endpoints
  llm_model: qwen2.5       # required when enabled
  vision_model: ""         # empty = no image description
  embedding_model: nomic-embed-text  # required when enabled
  transcription_model: ""  # empty = no audio transcription
  embedding_dimension: 384 # must match the embedding model's output dimension
  remote_authorized: false # ADR-002 gate: must be true if base_url is not local
```

**Priority rule**: `smb.host` takes priority over `local.path`.
`moc.output_dir` is required — error if missing.

**Secrets**: never put SMB passwords or API keys in a config.yaml committed to
version control. Use `--password` CLI flags, the `MEDIACTL_SMB_USER` /
`MEDIACTL_SMB_PASS` environment variables, or a local-only config.yaml (it is in
`.gitignore`).

## Usage

### Scan

```bash
# Scan from config
mediactl scan

# Scan specific SMB share (overrides config)
mediactl scan smb://media-server/archive --username user --password pass

# Scan local path (dry run)
mediactl scan /Volumes/Media --dry-run

# Resume interrupted scan (skip files already indexed)
mediactl scan --resume

# Exclude patterns, limit workers, skip metadata extraction
mediactl scan --exclude "*.tmp" --exclude ".Spotlight*" --workers 4 --no-metadata
```

### Detect Duplicates

```bash
mediactl dedupe

# Preview without marking duplicates
mediactl dedupe --dry-run
```

### Generate Obsidian MOCs

```bash
mediactl generate-moc

# Custom output dir / preview
mediactl generate-moc --output-dir /path/to/vault
mediactl generate-moc --dry-run
```

### Generate knowledge-graph sidecars

Emits one Artifact-sidecar Markdown file per indexed file (YAML frontmatter +
short body), matching the format a downstream graph compiler (e.g. Graphify)
expects as input. Only deterministic facts mediactl actually knows are filled in
— path, hash, timestamps, MOC membership, duplicate status — never topics,
entities, or summaries. `status: inventoried` / `needs_enrichment: true` mark
that clearly for whatever processes the sidecar next.

Disabled by default. Requires `sidecars.enabled: true` and `sidecars.output_dir`
in config.yaml.

**Create-only by default**: once a sidecar exists, later runs skip it rather than
overwrite it, since an agentic harness may have since enriched it by hand (added
topics, a summary, curated relationships). Use `--force` to intentionally
regenerate from scratch.

```bash
mediactl generate-sidecars

# Overwrite existing sidecars (destroys any manual enrichment — use deliberately)
mediactl generate-sidecars --force

# Preview
mediactl generate-sidecars --dry-run
```

### Statistics

```bash
mediactl stats
```

Total files and storage, duplicate count with recoverable space, top extensions,
recent scan runs.

### Search

```bash
mediactl find "invoice"
mediactl find "vacation" --limit 20
```

Keyword search over filename and path. For meaning-based search, use the
Semantic Knowledge Engine (below) or its MCP tools.

### Backup

Incrementally back up a local folder to a local/mounted path or an SMB
destination. Only files whose content changed since the last sync are copied;
sync state is kept in a local JSON file (never stored at the destination).

Disabled by default. Requires `backup.enabled: true` and
`backup.destination` in config.yaml (source falls back to `local.path`).

```bash
mediactl backup

# Override source / destination for one run
mediactl backup /path/to/source --destination smb://nas/backup/docs

# Preview what would be copied
mediactl backup --dry-run
```

### Initialize database

```bash
mediactl init-db
```

Creates the schema at `database.path` without scanning. (Every other command
initializes the DB implicitly.)

## Semantic Knowledge Engine

Turns indexed media into a queryable knowledge base. Per asset, the pipeline:
claims an atomic per-asset lock → computes SHA256 (reusing the existing record
for duplicate content, so duplicates cost no LLM calls) → analyses content with
the extension's processor (image / video / audio / document) → embeds the text
→ persists record, file links, and vector in one transaction. Unchanged files
are skipped on re-run via a stored content hash.

On top of the per-asset pass, bounded collection-level sweeps run:
- **Relationship reasoning** — an LLM proposes directed relationships between a record and its vector-retrieved candidates; only edges backed by an actually-retrieved candidate with a justification are persisted
- **Entity resolution** — the same real-world entity ("Alice", "alice ", "ALICE") collapses to one canonical `Entity` row, interconnecting the graph
- **Discovery** — groups records by shared event-type entity or (date, location) pair and validates cross-record associations the per-asset pass missed
- **Clustering** — groups semantically similar records into clusters (idempotent via cluster fingerprint)
- **Refinement** — an LLM confirms or rejects each proposed relationship edge; only `proposed` edges are ever touched
- **Consolidation** — mechanical staleness sync (a record stays `done` only while its linked files still support it) plus one LLM-written insight per cluster

Every sweep is bounded (no exhaustive pairwise), idempotent, and DB-only. A
crashed run never wedges the engine: state is reconciled on the next start.

**Local-first (ADR-002)**: content is sent only to `semantic.base_url`. A
non-local endpoint requires explicitly setting `remote_authorized: true` — the
engine refuses to run against a remote server otherwise.

### CLI

```bash
# Run the pipeline over eligible files (creates job 'manual' if absent)
mediactl knowledge run

# Scope a run by extension and/or directory prefix (refreshes the job's saved scope)
mediactl knowledge run --job full-scan --extensions txt,pdf,jpg --dirs Documents,Photos

# Show jobs, last run status, and asset-state counts
mediactl knowledge status

# List recent knowledge records
mediactl knowledge list --limit 20
```

Requires `semantic.enabled: true` plus `llm_model` and `embedding_model`.
Optional capabilities switch on by configuring their model: `vision_model`
(image descriptions), `transcription_model` (audio transcription).

### Obsidian export of the knowledge base

The knowledge base can be projected into Markdown notes under
`<output_dir>/mediahub-knowledge/`: one note per record, a MOC per topic, and
a MOC per entity, with `[[wikilinks]]` resolving to real notes. The export is
read-only against the database and diff-not-clobber: a note you edited by hand
is left as-is, orphaned notes are counted but never deleted. It is exposed
programmatically (`mediactl.semantic.export.export_vault`) for use by scripts
and agents.

## Web dashboard

```bash
mediactl serve --config config.yaml [--host 127.0.0.1] [--port 8000]
```

Serves the API and (when built) the React dashboard on one port. OpenAPI docs
at `/docs`.

- **Overview** — KPI tiles (files, size, duplicates, scan runs), files-by-extension bars, storage split meter, scan-activity trend, recent files, activity feed
- **Files** — searchable/filterable/sortable/paginated table; click a row to preview
- **Activity** — scan history and per-run trend
- **Knowledge** — knowledge records with status, topics, entities; record detail with related records; semantic job list and run triggers
- **Operations** — trigger scan/dedupe jobs from the browser with live progress, and delete files (with a confirm dialog showing what deletion would do)

**Previews**: images inline, video/audio in HTML5 players (seekable via HTTP
Range), PDFs in-browser. Content is streamed from `GET /api/content/{id}`;
remote (SMB) files are only streamed when the file's host matches the
configured NAS — otherwise the API refuses (403) and the UI offers a download
fallback.

**Operations are token-gated, fail-closed**: set `MEDIAHUB_API_TOKEN` (env var)
to enable scan/dedupe/delete from the web. Unset token → operations disabled
(503); wrong token → 401 (constant-time comparison). A read-only deployment
simply leaves it unset.

**File deletion is destructive**: `DELETE /api/file/{id}` removes the actual
file from disk or NAS *and* its index record. Index changes are staged first and
committed only after the storage delete succeeds, so a failed delete never drops
an index row for a file that still exists. Deleting a duplicate group's canonical
promotes the next in-line copy.

### Dashboard development

Two terminals (see `web/README.md` for details):

```bash
# 1. API — serves /api on :8000
mediactl serve --config config.yaml

# 2. Frontend — Vite dev server on :5173, proxies /api → :8000
cd web && npm install && npm run dev
```

Production build: `cd web && npm run build` (bundles to `web/dist/`, served by
the API at `/`).

## MCP server (for agentic coding harnesses)

`mediahub-mcp` exposes the index and knowledge base as read-only MCP tools, so
Claude Code (or any other MCP client) can look up files during a conversation —
"where is that vacation photo", "does this file have duplicates", "what's in
this folder" — without you switching to a terminal. It queries `mediahub.db`
directly through a dedicated read-only SQLite connection (`mode=ro`), enforced
by SQLite itself, so it can never write to the index — safe to run alongside a
live `scan`.

**File tools**: `mediahub_find_files`, `mediahub_get_file`,
`mediahub_list_directory`, `mediahub_find_duplicates`, `mediahub_stats`.

**Knowledge tools** (require a semantic-enabled config, since
`mediahub_semantic_search` builds model providers from it):
`mediahub_semantic_search`, `mediahub_get_knowledge_record`,
`mediahub_get_related_files`, `mediahub_find_by_entity`,
`mediahub_find_by_topic`, `mediahub_traverse_knowledge_graph`,
`mediahub_get_knowledge_stats`.

```bash
# Point it at a config.yaml (reads database.path from it)
mediahub-mcp --config /path/to/config.yaml

# Or point it directly at the index
mediahub-mcp --db-path /path/to/mediahub.db

# Long-lived HTTP server instead of stdio
mediahub-mcp --transport streamable-http --host 127.0.0.1 --port 8000
```

Register it with Claude Code as a local (stdio) MCP server, e.g. in
`.mcp.json`:

```json
{
  "mcpServers": {
    "mediahub": {
      "command": "/path/to/app/.venv/bin/mediahub-mcp",
      "args": ["--db-path", "/path/to/mediahub.db"]
    }
  }
}
```

Or, with the HTTP transport:

```json
{
  "mcpServers": {
    "mediahub": {
      "url": "http://localhost:8000/mcp"
    }
  }
}
```

## Docker deployment

The container runs the full dashboard + API (entrypoint `mediactl.webapp`),
configured entirely from environment variables — no config file required. The
index is never baked into the image; it's bind-mounted from the host at
container start, via `MEDIAHUB_DB_DIR` in `.env`. An empty mount works out of
the box: the index is created on first run, so you can scan from the dashboard.

```bash
cp .env.example .env
# edit .env: set MEDIAHUB_DB_DIR, pick a scan source (SMB or local),
# and optionally set MEDIAHUB_API_TOKEN to enable web operations

docker compose up -d --build
# or: scripts/start-docker.sh (builds, waits for healthcheck, prints the URL)
```

The dashboard is then reachable at `http://localhost:8000` (port from
`MEDIAHUB_PORT`). Key `.env` variables:

| Variable | Purpose |
|---|---|
| `MEDIAHUB_DB_DIR` | Host directory holding `mediahub.db` (mounted at `/data`) |
| `MEDIAHUB_PORT` | Host port for dashboard + API (default 8000) |
| `MEDIAHUB_API_TOKEN` | Bearer token enabling web scan/dedupe/delete; empty = read-only dashboard |
| `MEDIAHUB_SMB_HOST` / `MEDIAHUB_SMB_SHARE` | SMB scan source (NAS must be reachable on port 445) |
| `MEDIACTL_SMB_USER` / `MEDIACTL_SMB_PASS` | SMB credentials |
| `MEDIAHUB_LOCAL_PATH` | Local scan source (in-container path, e.g. `/media`) — used when no SMB host is set |

`config.yaml` is mounted into the container at `/data/config.yaml`, so
`docker exec mediahub mediactl <cmd>` works with the same config as on the host.

## Development

```bash
cd app/

# Install deps
make install

# Run tests
make test

# Lint
make lint

# Type check
make typecheck

# Coverage
make test-cov
```

## Architecture

```
app/
├── mediactl/
│   ├── cli.py              # Typer CLI entry point (scan/dedupe/moc/sidecars/stats/find/backup/init-db/serve/knowledge)
│   ├── config.py           # config.yaml loading + validation
│   ├── logging_setup.py    # structlog + Rich
│   ├── fingerprint.py      # Streaming MD5/SHA256 hashing
│   ├── scan.py             # Scan orchestration (incremental, resumable)
│   ├── dedupe.py           # Duplicate detection + canonical selection
│   ├── moc.py              # Obsidian MOC generator
│   ├── sidecars.py         # Artifact-sidecar generator (Graphify/knowledge-graph input)
│   ├── query.py            # Read-only index query helpers (shared by CLI + webapp)
│   ├── jobs.py             # In-memory background job runner for the dashboard (scan/dedupe)
│   ├── webapp.py           # FastAPI dashboard API + static UI serving (also the container entrypoint)
│   ├── mcp_server.py       # `mediahub-mcp` MCP server (stdio + streamable-http)
│   ├── db/
│   │   ├── models.py       # SQLModel table definitions (files, scans, tags, file_tags)
│   │   └── session.py      # SQLite engine + session factory (+ read-only variant)
│   ├── scanner/
│   │   ├── base.py         # Abstract BaseScanner
│   │   ├── local.py        # Local filesystem scanner
│   │   └── smb.py          # SMB scanner (smbprotocol)
│   ├── backup/
│   │   ├── base.py         # Abstract BaseBackupTarget
│   │   ├── local.py        # Local/mounted destination
│   │   ├── smb.py          # SMB destination
│   │   ├── engine.py       # Incremental copy engine (content-hash based)
│   │   └── state.py        # Sync-state persistence
│   ├── metadata/           # Deterministic metadata plugins (scan-time)
│   │   ├── base.py         # MetadataPlugin ABC (plugin interface)
│   │   ├── images.py       # Pillow + EXIF
│   │   ├── video.py        # ffprobe
│   │   ├── audio.py        # mutagen
│   │   └── documents.py    # PyMuPDF + python-docx
│   └── semantic/           # Semantic Knowledge Engine (opt-in)
│       ├── pipeline.py     # Per-asset flow: claim → hash → analyse → embed → persist
│       ├── processors/     # Per-extension content analysis (image/video/audio/document)
│       ├── providers/      # LLM/embedding/transcription clients (litellm, OpenAI-compatible)
│       ├── search.py       # sqlite-vec KNN retrieval + cosine scoring
│       ├── relationships.py# LLM relationship proposals (candidate-validated)
│       ├── entities.py     # Entity resolution / canonicalization
│       ├── discovery.py    # Cross-record association sweep (bounded)
│       ├── clustering.py   # Automatic record clustering (idempotent)
│       ├── refinement.py   # LLM confirm/reject of proposed edges
│       ├── consolidation.py# Staleness sync + per-cluster insight synthesis
│       ├── export.py       # Obsidian projection of the knowledge base (diff-not-clobber)
│       ├── query.py        # Read-only knowledge query layer (shared by MCP + webapp)
│       ├── jobs.py         # Semantic job/run lifecycle + crash reconciliation
│       ├── models.py       # Knowledge tables (SQLModel)
│       └── schemas.py      # Pydantic response schemas for LLM output
├── web/                    # React + TypeScript + Tailwind dashboard (Vite)
│   └── src/pages/          # Dashboard, Files, Activity, Knowledge, Operations
└── tests/                  # Pytest suite (CLI, scanner, dedupe, moc, sidecars, backup,
                            # webapp, MCP, and the full semantic engine)
```

## Database

SQLite at `./mediahub.db` (configurable). Core schema: `files`, `scans`,
`tags`, `file_tags`. `files.extra_metadata` holds the full JSON metadata plugin
output (EXIF, dimensions, duration, ID3 tags, page count, ...) beyond the
normalized columns.

When the Semantic Knowledge Engine is enabled, additional tables are created:
`knowledge_records`, `knowledge_files`, `entities`, `knowledge_entities`,
`relationships`, `knowledge_clusters`, `knowledge_cluster_members`,
`semantic_jobs`, `semantic_job_runs`, `semantic_asset_state`, plus the
sqlite-vec virtual table `vec_knowledge` for embeddings.

The SQLite index is the single source of truth for the whole tool — MOCs,
sidecars, knowledge exports, the dashboard, and the MCP server are all
generated/queried from it directly, not from a separate derived database.

## Plugin Architecture

Deterministic metadata plugins (scan-time) implement:

```python
from mediactl.metadata.base import MetadataPlugin

class MyPlugin(MetadataPlugin):
    def supports(self, file_type: str) -> bool: ...
    def process(self, file_path: Path) -> dict[str, Any]: ...
```

The Semantic Knowledge Engine has its own processor plugin system
(`mediactl.semantic.processors`) for per-extension content analysis, and its
model clients are swappable behind `mediactl.semantic.providers` (any
OpenAI-compatible endpoint works).

## Tech Stack

| Purpose | Library |
|---|---|
| CLI | Typer + Rich |
| ORM | SQLModel (SQLite, WAL) |
| SMB | smbprotocol |
| Hashing | hashlib (stdlib) |
| Images | Pillow |
| PDFs | PyMuPDF |
| Video | ffprobe (subprocess) |
| Audio | mutagen |
| Semantic models | litellm (OpenAI-compatible: Ollama, etc.) |
| Vector search | sqlite-vec |
| Dashboard API | FastAPI + uvicorn |
| Dashboard UI | React + TypeScript + Tailwind (Vite) |
| Agent integration | MCP (stdio + streamable-http) |
| Logging | structlog + Rich |
| Packaging | uv |
| Linting | Ruff |
| Types | Mypy |
| Tests | Pytest |
