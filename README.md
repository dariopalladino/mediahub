# MediaHub CLI (mediactl)

CLI to build your Media Server database, find any file with semantic searches, generate deduplication reports and Map of Contents (MOC) stored as Obsidian Vault compatible [[wikilinks]]

## What it does

- Recursively scans SMB network shares or local directories
- Indexes all files into a local SQLite database
- Detects duplicate files by content hash (SHA256) — independent of filename
- Extracts metadata: EXIF (images), ffprobe (video), mutagen (audio), PyMuPDF/python-docx (documents)
- Generates Obsidian-compatible Maps of Content (MOCs) and Artifact-sidecar
  Markdown files for knowledge-graph tools (e.g. Graphify)
- Ships an MCP server (`mediahub-mcp`) exposing the index as read-only tools —
  file lookup, directory listing, duplicates, stats — for agentic coding
  harnesses like Claude Code to query during a conversation
- Fully incremental — skips unchanged files on rescan
- Read-only by default — no file is ever modified or deleted

## Requirements

- Python 3.12+
- macOS or Linux
- `uv` (installed automatically — see Setup)
- `ffprobe` (optional, for video metadata): `brew install ffmpeg`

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

database:
  path: ./mediahub.db

moc:
  output_dir: ./vault    # required
```

**Priority rule**: `smb.host` takes priority over `local.path`.
`moc.output_dir` is required — error if missing.

**Secrets**: never put SMB passwords in config.yaml committed to version control. Use `--password` CLI flag or a local-only config.yaml (it is in `.gitignore`).

## Usage

### Scan

```bash
# Scan from config
mediactl scan

# Scan specific SMB share (overrides config)
mediactl scan smb://media-server/archive --username user --password pass

# Scan local path (dry run)
mediactl scan /Volumes/Media --dry-run

# Resume interrupted scan
mediactl scan --resume

# Exclude patterns, limit workers
mediactl scan --exclude "*.tmp" --exclude ".Spotlight*" --workers 4
```

### Detect Duplicates

```bash
mediactl dedupe

# Preview without writing
mediactl dedupe --dry-run
```

### Generate Obsidian MOCs

```bash
mediactl generate-moc

# Custom output dir
mediactl generate-moc --output-dir /path/to/vault

# Preview
mediactl generate-moc --dry-run
```

### Generate knowledge-graph sidecars

Emits one Artifact-sidecar Markdown file per indexed file (YAML frontmatter +
short body), matching the format a downstream graph compiler (e.g. Graphify)
expects as input. Only deterministic facts mediactl actually knows are filled in
— path, hash, timestamps, MOC membership, duplicate status — never topics,
entities, or summaries, since mediactl has no content-understanding pipeline.
`status: inventoried` / `needs_enrichment: true` mark that clearly for whatever
processes the sidecar next.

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

### Search

```bash
mediactl find "invoice"
mediactl find "vacation" --limit 20
```

### MCP server (for agentic coding harnesses)

`mediahub-mcp` exposes the index as read-only MCP tools, so Claude Code (or any
other MCP client) can look up files during a conversation — "where is that
vacation photo", "does this file have duplicates", "what's in this folder" —
without you switching to a terminal. It queries `mediahub.db` directly through
a dedicated read-only SQLite connection (`mode=ro`), enforced by SQLite itself,
so it can never write to the index — safe to run alongside a live `scan`.

Tools: `mediahub_find_files`, `mediahub_get_file`, `mediahub_list_directory`,
`mediahub_find_duplicates`, `mediahub_stats`.

```bash
# Point it at a config.yaml (reads database.path from it)
mediahub-mcp --config /path/to/config.yaml

# Or point it directly at the index
mediahub-mcp --db-path /path/to/mediahub.db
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

#### Running it as a docker container

stdio only makes sense for a client that spawns the process itself. The
docker image instead runs `mediahub-mcp --transport streamable-http`, a
long-lived HTTP server, so the container can stay running as a standing
service that any MCP client connects to over the network.

`mediahub.db` is never baked into the image — it's bind-mounted from the
host at container start, via `MEDIAHUB_DB_DIR` in `.env`:

```bash
cp .env.example .env
# edit .env: set MEDIAHUB_DB_DIR to the host directory containing mediahub.db

docker compose up -d --build
```

The server is then reachable at `http://localhost:8000/mcp` (port from
`MEDIAHUB_MCP_PORT` in `.env`, default 8000). Register it as an HTTP MCP
server in `.mcp.json`:

```json
{
  "mcpServers": {
    "mediahub": {
      "url": "http://localhost:8000/mcp"
    }
  }
}
```

The container only ever opens `mediahub.db` read-only (`mode=ro`), so it's
safe to run alongside a `mediactl scan`/`dedupe` on the host writing to the
same file — same guarantee as the stdio server, just reachable over HTTP.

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
│   ├── cli.py              # Typer CLI entry point
│   ├── config.py           # config.yaml loading + validation
│   ├── logging_setup.py    # structlog + Rich
│   ├── fingerprint.py      # Streaming MD5/SHA256 hashing
│   ├── dedupe.py           # Duplicate detection + canonical selection
│   ├── moc.py              # Obsidian MOC generator
│   ├── sidecars.py         # Artifact-sidecar generator (Graphify/knowledge-graph input)
│   ├── query.py            # Read-only index query helpers (shared by CLI + MCP server)
│   ├── mcp_server.py       # `mediahub-mcp` MCP server
│   ├── db/
│   │   ├── models.py       # SQLModel table definitions
│   │   └── session.py      # SQLite engine + session factory (+ read-only variant)
│   ├── scanner/
│   │   ├── base.py         # Abstract BaseScanner
│   │   ├── local.py        # Local filesystem scanner
│   │   └── smb.py          # SMB scanner (smbprotocol)
│   └── metadata/
│       ├── base.py         # MetadataPlugin ABC (plugin interface)
│       ├── images.py       # Pillow + EXIF
│       ├── video.py        # ffprobe
│       ├── audio.py        # mutagen
│       └── documents.py    # PyMuPDF + python-docx
└── tests/
    ├── test_scanner.py
    ├── test_fingerprint.py
    ├── test_dedupe.py
    ├── test_moc.py
    ├── test_sidecars.py
    └── test_query.py
```

## Database

SQLite at `./mediahub.db` (configurable). Schema: `files`, `scans`, `tags`, `file_tags`.
`files.extra_metadata` holds the full JSON metadata plugin output (EXIF,
dimensions, duration, ID3 tags, page count, ...) beyond the normalized columns.

The SQLite index is the single source of truth for the whole tool — MOCs,
sidecars, and the MCP server are all generated/queried from it directly, not
from a separate derived database.

## Plugin Architecture

Future AI enrichment plugins (OCR, Whisper, CLIP, LLM tagging) implement:

```python
from mediactl.metadata.base import MetadataPlugin

class MyPlugin(MetadataPlugin):
    def supports(self, file_type: str) -> bool: ...
    def process(self, file_path: Path) -> dict[str, Any]: ...
```

## Tech Stack

| Purpose | Library |
|---|---|
| CLI | Typer |
| ORM | SQLModel |
| SMB | smbprotocol |
| Hashing | hashlib (stdlib) |
| Images | Pillow |
| PDFs | PyMuPDF |
| Video | ffprobe (subprocess) |
| Audio | mutagen |
| Logging | structlog + Rich |
| Packaging | uv |
| Linting | Ruff |
| Types | Mypy |
| Tests | Pytest |
