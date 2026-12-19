# Semantic Knowledge Engine — Design

Date: 2026-12-06
Status: Proposed (pending approval)
Repo: mediahub (`app/` = mediactl backend + web frontend)

## Intent and why

MediaHub today indexes files (SQLite), extracts technical metadata, dedupes, and
generates MOCs. It does not understand *content*. The Semantic Knowledge Engine
adds that layer: AI analysis of indexed files producing a persistent,
interconnected knowledge base — what each file means, which entities and topics
it involves, how files relate across media types and directories — plus the
collection-level reasoning that emerges only from looking at the whole library.

Three levels of intelligence, per accepted architecture:

| Level | Question answered |
|---|---|
| Metadata (existing) | What is this file? |
| Semantic knowledge (new, phases 1–2) | What does this file mean? |
| Knowledge reasoning (new, phases 3–5) | How does this file contribute to understanding the whole collection? |

## Goals

- Autonomous, configurable semantic processing of indexed files.
- Persistent knowledge base: records, entities, embeddings, typed relationships, jobs, history — all in the existing SQLite database.
- Incremental, resumable, idempotent processing; independent of filesystem scanning.
- Cross-media relationship discovery (e.g. five files in different directories, different formats, same event).
- Integration points: CLI, web frontend (new Knowledge section), MCP server (read-only tools), Obsidian-compatible Markdown projection.
- Local-first AI; explicit authorization before any content leaves the machine (ADR-002).

## Non-goals

- No separate vector DB or graph database (ADR-001: SQLite + sqlite-vec + relational node/edge tables).
- No multi-agent framework; bounded, independently testable agentic workflows (ADR-003).
- No modification/movement/deletion of original files by the semantic agent.
- No real-time processing; batch jobs with scheduling are sufficient.
- Not a general-purpose RAG product — the knowledge base serves MediaHub's own UI, MCP consumers, and Obsidian.

## Anti-goals (failure even if technically working)

- Fabricated or unsupported relationships presented as fact.
- Re-processing unchanged content (wasted cost, eroded trust).
- Semantic agent with write access to original files or shell execution.
- Knowledge base that drifts out of sync with the media index (stale records for changed/deleted files).
- Obsidian export that overwrites user-authored notes or emits broken wikilinks.

## Constraints

- Python 3.12, SQLModel, FastAPI, typer CLI, React + Vite web (existing stack).
- SQLite single writer (WAL); existing `JobManager` enforces one running job — semantic jobs must coexist with scan/dedupe without SQLITE_BUSY contention.
- ORACE-governed repo: this work is Governed mode; task registered in `.spec/20_backlog/TASKS.md`, routed via `scripts/orace.py`; ADRs 001–003 are binding.
- File contents are untrusted data, never agent instructions (prompt-injection defense).
- Structured AI output validated against Pydantic schemas.

## Approaches considered

| Approach | Trade-off | Outcome |
|---|---|---|
| **A. Extend existing SQLite + in-process pipeline** (sqlite-vec, relational graph tables, processor plugins extending `MetadataPlugin`, DB-backed job layer) | Single store, single migration system, transactional consistency; vector/graph features hand-rolled but scale (≤100k records) is fine | **Chosen** — matches ADR-001/002/003, reuses existing conventions |
| B. Dedicated vector DB (Qdrant/LanceDB) + SQLite records | Purpose-built ANN search; second store to deploy, back up, and keep consistent manually | Rejected — operational burden, cross-store consistency is manual (ADR-001) |
| C. Dedicated graph DB (Neo4j) + SQLite records | Native traversal; heaviest burden, overkill at ≤100k nodes, third consistency surface | Rejected (ADR-001) |

The user's spec proposed A; the repo's accepted ADRs independently arrived at A. No re-litigation needed.

## Architecture

```
MediaHub CLI / Web App          (config, scheduling, manual execution)
        |
Job Scheduler & Persistent Queue  (DB-backed jobs; extends existing JobManager pattern)
        |
File-type Processors              images / documents / audio / video / text
        |                          (extend MetadataPlugin interface)
Semantic Intelligence Engine      content understanding, entity extraction,
        |                          embedding generation, relationship reasoning
Persistent Knowledge Base         SQLite: records, entities, embeddings (sqlite-vec),
        |                          relationships (node/edge tables), jobs, history
        +--> Web UI (Knowledge section)
        +--> Obsidian Vault (Markdown projection, derived artifact)
        +--> MCP Server (read-only tools)
```

### Pipeline (per asset, 8 stages)

1. Discover eligible files from existing index (filter: category/extension/directory, incremental by hash).
2. Extract content via file-type processor (reuse existing metadata extraction where possible — EXIF, ID3, page text).
3. Analyse content with configured AI model (provider-agnostic interface: LLM, vision, embedding, transcription).
4. Generate structured semantic metadata (Pydantic-validated).
5. Generate embedding(s).
6. Retrieve candidate related records (embedding similarity + metadata overlap).
7. Validate candidates via semantic reasoning → typed, justified relationships.
8. Persist transactionally; update knowledge base state.

Properties: incremental (skip unchanged hashes), resumable (per-asset checkpoints in job history), idempotent (re-run on same hash is a no-op or deterministic refresh), independent of scanning (reads `files` table, never walks the filesystem).

### Knowledge record model

Per analysed asset: knowledge ID (stable), file_id + sha256 refs, semantic title/description, summary, topics/keywords, named entities, dates/locations, embedding(s), relationships (via edge table), evidence + confidence per claim, processed_at, model/processor version, status.

- Extracted facts vs AI interpretations are distinguished (source field: `extracted` | `inferred`).
- Missing information is left null, never fabricated.
- Identical sha256 → shared analysis (content-level record), individual file references preserved.

### Relationship model

Typed edges: `related_to`, `same_topic`, `same_event`, `same_entity`, `references`, `derived_from`, `semantic_similarity`, `part_of`.

Each edge: source, target, type, justification (text), evidence (refs to supporting claims/fields), confidence [0..1], created_at, status (`proposed` | `confirmed` | `rejected`).

Candidate generation is bounded (top-k by embedding similarity + entity/topic overlap) — no exhaustive pairwise. Validation step reasons over candidates; unsupported associations are dropped, not stored at low confidence.

### Jobs and scheduling

New DB-backed job layer (tables: `semantic_jobs`, `semantic_job_runs`/history) coexisting with the existing in-memory `JobManager`:

- Filters: file category, extension, directory.
- Trigger: manual or cron schedule (APScheduler with persistent job state).
- Incremental vs forced reprocess; batch size and concurrency limits.
- Provider/model selection per job.
- Resource/cost limits (token budgets, max files).
- Pause / resume / cancel / retry; per-asset checkpoints so interruption loses at most one asset.
- Survives restarts (state in SQLite, not JSON mirror).
- Conflicting processing of the same asset prevented by per-file status lock in DB.

Exposed via CLI (`mediactl knowledge ...`) and web API (equivalent to existing job endpoints).

### AI provider abstraction

Provider-independent interfaces for: language, vision, embedding, transcription models. Local (Ollama) default when configured; remote providers require explicit per-provider authorization in config (ADR-002 gate). All responses validated against Pydantic schemas; schema-invalid output is a retryable error, not silently accepted.

### Obsidian projection

Optional Markdown export: YAML frontmatter (stable knowledge IDs), summaries, original file refs, wikilinks between related records, topic MOCs and entity MOCs. DB is authoritative; export is a derived artifact regenerated from the DB. User-authored content in the vault is never overwritten (export writes to a dedicated subfolder; existing files there are diffed, not clobbered).

### MCP tools (read-only additions)

`semantic_search`, `get_knowledge_record`, `get_related_files`, `find_by_entity`, `find_by_topic`, `traverse_knowledge_graph`, `get_knowledge_stats`.

## Technology choices (validated against codebase)

| Component | Choice |
|---|---|
| Knowledge store | Existing SQLite (SQLModel) |
| Vector search | sqlite-vec, same database file |
| Knowledge graph | Relational node/edge tables |
| Scheduling | APScheduler, persistent job state in SQLite |
| Structured AI output | Pydantic v2 |
| Local inference | Ollama (default when configured), via litellm — any OpenAI-compatible endpoint works through the same provider interface |
| Transcription | Whisper (local model via provider interface) |
| OCR | Tesseract (optional, behind processor) |
| Graph visualization | Cytoscape.js in web frontend |
| Portability | Markdown + YAML + wikilinks (Obsidian) |

## Phased implementation plan

| Phase | Scope | Deliverables |
|---|---|---|
| **01 — Semantic foundation** | Knowledge schema + migrations, processor interface (extends `MetadataPlugin`), AI provider abstraction, DB-backed persistent job execution | Schema, interfaces, job layer; tests + docs |
| **02 — Content understanding** ✅ | Document (PDF/DOCX/TXT/MD) and image processors, structured knowledge records, embeddings | Working analysis for text+image files; tests + docs |
| **03 — Knowledge discovery** ✅ | Semantic search, entity resolution, relationship reasoning, concept/event discovery | Graph populated with justified edges; tests + docs |
| **04 — Integration** ✅ | Web Knowledge section, scheduling UI, Obsidian export, MCP tools | All integration surfaces; tests + docs |
| **05 — Advanced intelligence** ✅ | Audio/video processors, automatic clustering, knowledge consolidation agent (periodic re-reasoning over existing records), relationship refinement | Full pipeline; tests + docs |

Each phase: automated tests, documentation, regression on existing suite (`python3 -m unittest discover -s tests`).

**Phase 02 — implemented.** Document processors (`TextProcessor`, `PdfProcessor`, `DocxProcessor`) and the
`ImageProcessor` (vision hook) are registered at import time in `mediactl/semantic/processors/__init__.py`;
the pipeline analyses text and image files end-to-end into structured `KnowledgeRecord`s with embeddings in the
`vec_knowledge` table. Cross-media embeddings (a text file and an image both get vec rows) are covered by
`tests/test_semantic_phase02_pipeline.py`. Full regression suite green (183 tests).

**Phase 03 — implemented.** Bounded semantic search (`mediactl/semantic/search.py`:
top-k retrieval by embedding cosine similarity with a configurable threshold, excluding the
query record itself and stale records), entity resolution (`entities.py`: canonical entities,
first-seen-wins on normalized name, records linked to their entities), relationship reasoning
(`relationships.py`: bounded candidate generation + LLM validation with a fabrication guard —
proposals targeting non-retrieved records are dropped, never stored), and concept/event discovery
(`discovery.py`: a bounded sweep grouping records by shared event-type entities and date/location
pairs, reusing the same validation). All four are wired into pipeline stages 6-7 in
`mediactl/semantic/pipeline.py`: per processed asset, entity resolution runs after persist and
stages 6-7 retrieve + validate real candidates; `run_pipeline` ends with one bounded discovery
sweep. The graph is populated with justified, evidence-based edges (status `proposed`, non-empty
justification). Retrieval parameters are tunable config (`semantic.top_k`, `semantic.similarity_threshold`).
Covered by `tests/test_semantic_search.py`, `test_semantic_entities.py`, `test_semantic_relationships.py`,
`test_semantic_discovery.py`, and the end-to-end `tests/test_semantic_phase03_pipeline.py`.

**Phase 04 — implemented.** All four integration surfaces over the phase-01..03 knowledge base:
a read-only query layer (`mediactl/semantic/query.py`: records, detail, related, stats, entity
lookup) that every surface shares; seven read-only MCP tools (`mediactl/mcp_server.py`) with a
clean-error guard so a downed embedding backend returns structured JSON rather than raising; web
endpoints (`mediactl/webapp.py`: read-only knowledge routes plus token-gated job create/run,
fail-closed 503/401); and an Obsidian export (`mediactl/semantic/export.py`) that projects the
knowledge base into Markdown notes under a dedicated `mediahub-knowledge/` subfolder with a
diff-not-clobber rule (user-edited notes are never overwritten; orphaned files counted, never
deleted). The web frontend (`web/src/pages/Knowledge.tsx`) adds a Knowledge section — stats,
records list with click-through detail and related records, and a scheduling panel to create/run
semantic jobs — wired into the router and sidebar. Covered by `tests/test_semantic_query.py`,
`test_mcp_semantic.py`, `test_webapp_semantic.py`, and `test_semantic_export.py`. Full regression
suite green (238 tests); web build clean under `tsc -b` strict.

**Phase 05 — implemented.** Audio and video processors (`mediactl/semantic/processors/audio.py`,
`video.py`) transcribe through the transcription provider (capability-gated: no `transcription_model`
configured means the asset is skipped, never a failure) and analyse the transcript with the same
`<data>`-wrapped LLM path as every other processor — no shell, ffmpeg, or subprocess. Automatic
clustering (`mediactl/semantic/clustering.py`) links non-stale records with embeddings via bounded
retrieval, forms connected components of size 2..`MAX_CLUSTER_SIZE` (16), and is fingerprint-idempotent
(a cluster's member-set hash: unchanged clusters are left alone, vanished ones deleted members-first);
each new cluster gets one best-effort LLM naming call (parse failure leaves the name unset, never
raises). Bounded relationship refinement (`mediactl/semantic/refinement.py`) re-reasons over at most
`MAX_REFINE_PER_SWEEP` (50) `proposed` edges per sweep, confirming or rejecting each with a
justification merged into the edge's evidence. The consolidation agent (`mediactl/semantic/consolidation.py`)
does two things: a mechanical staleness sync (a record whose linked files no longer support it —
missing File row, or asset state not `done` for the file's current hash — is marked `stale`, so stale
records drop out of retrieval, clustering, and refinement) and per-cluster insight synthesis (one LLM
call per cluster without an insight, storing the insight with a 0..1 confidence). All four sweeps are
wired into `run_pipeline`'s final sweep in `mediactl/semantic/pipeline.py` as best-effort passes —
staleness sync first, then discovery (phase 03), clustering, refinement, consolidation — each in its
own session with a failure logged without failing the run. Covered by
`tests/test_semantic_audio_video_processors.py`, `test_semantic_clustering.py`,
`test_semantic_refinement.py`, `test_semantic_consolidation.py`, and the end-to-end
`tests/test_semantic_phase05_pipeline.py`.

## Acceptance criteria (from spec, verbatim)

- Unchanged content is not unnecessarily reprocessed.
- Interrupted jobs resume reliably.
- Duplicate files reuse semantic analysis.
- Relationships are explainable and evidence-based.
- Changed or deleted files do not leave invalid active relationships.
- Semantic search works across different media types.
- Obsidian exports remain consistent with the database.
- Existing MediaHub functionality passes regression tests.

## Builder's discretion (left to implementation)

- Exact table/column naming within the schema conventions of `mediactl/db/models.py`.
- Top-k values and similarity thresholds for candidate retrieval (tunable config, sensible defaults).
- Specific Ollama model recommendations per capability.
- Web UI layout details within the existing design system (pages: `web/src/pages/`, components in `web/src/components/`).
- Checkpoint granularity within the per-asset minimum.

## Decisions already made (not open)

- SQLite authoritative store, sqlite-vec, relational graph — ADR-001.
- Local-first AI with explicit remote gate — ADR-002.
- Bounded agentic workflows, no multi-agent framework — ADR-003.
- Three-level intelligence model including a scheduled consolidation agent (phase 5).
