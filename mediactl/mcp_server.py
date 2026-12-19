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

MCP server exposing the mediactl index (mediahub.db) as read-only tools, so an
agentic coding harness (Claude Code, etc.) can answer questions like "where is
this file", "tell me about this picture", "what else is in this folder", or
"does this have duplicates" during a conversation.

Read-only by construction: opens the index via
mediactl.db.session.get_readonly_session, a dedicated SQLite connection using
`mode=ro` — the OS/SQLite enforce this, not just application code. Safe to run
alongside a concurrent `mediactl scan` (WAL mode supports concurrent readers).

This is the only query surface over the index — see mediactl/query.py for the
underlying (non-MCP, independently testable) functions each tool wraps.

Usage:
    mediahub-mcp --config /path/to/config.yaml
    mediahub-mcp --db-path /path/to/mediahub.db
    MEDIACTL_DB_PATH=/path/to/mediahub.db mediahub-mcp

Defaults to stdio (the standard transport for a client that spawns this
process directly, e.g. Claude Code/Desktop's local MCP config). Pass
--transport streamable-http (or set MEDIACTL_MCP_TRANSPORT) to instead run a
long-lived HTTP server — used by the docker image, where the container is a
standing service reached over the network rather than spawned per-session.
"""
from __future__ import annotations

import argparse
import json
import os
import sys
from pathlib import Path
from typing import Annotated

from mcp.server.mcpserver import MCPServer
from mcp.types import ToolAnnotations
from pydantic import Field

from mediactl import query
from mediactl.config import Config
from mediactl.db.session import get_readonly_session
from mediactl.semantic import query as kquery
from mediactl.semantic.models import VecDimensionMismatch
from mediactl.semantic.providers import ConfigError, build_providers
from mediactl.semantic.providers.base import EmbeddingModel, ProviderError
from mediactl.semantic.search import semantic_search as _vec_search

DEFAULT_FIND_LIMIT = 20
DEFAULT_LIST_LIMIT = 100
MAX_LIMIT = 200

READ_ONLY = ToolAnnotations(
    read_only_hint=True,
    destructive_hint=False,
    idempotent_hint=True,
    open_world_hint=False,
)

# Set once by main() before mcp.run(); a single mediactl index per server process.
_db_path: Path | None = None

# The loaded Config, set by main() when the config file loads. Needed to build
# model providers for mediahub_semantic_search (ADR-002 remote gate). None when
# the db path came from --db-path / $MEDIACTL_DB_PATH (no config file loaded).
_cfg: Config | None = None

# Test seam: when set, mediahub_semantic_search uses this embedding model
# instead of building providers from _cfg (tests inject a constant-vector fake).
_embedding_override: EmbeddingModel | None = None


def _get_db_path() -> Path:
    if _db_path is None:
        raise RuntimeError("mediahub-mcp: db path not configured. This is a server bug — main() must set it.")
    return _db_path


def _error(message: str) -> str:
    return json.dumps({"error": message})


mcp = MCPServer("mediahub_mcp")


@mcp.tool(name="mediahub_find_files", annotations=READ_ONLY)
def mediahub_find_files(
    query_text: Annotated[
        str,
        Field(description="Substring to match against filename or full path (case-sensitive).", min_length=1, max_length=300),
    ],
    limit: Annotated[int, Field(description="Maximum results to return.", ge=1, le=MAX_LIMIT)] = DEFAULT_FIND_LIMIT,
) -> str:
    """Search the indexed media library by filename or path substring.

    Use this first when the user asks "where is <filename>" or references a
    file by name without giving a full path. Does NOT search file contents —
    only filenames and paths.

    Returns:
        JSON: {"query": str, "count": int, "files": [FileRecord, ...]}
        where FileRecord omits tags (use mediahub_get_file for full detail on
        one result). Empty "files" list if nothing matched.
    """
    with get_readonly_session(_get_db_path()) as session:
        results = query.find_files(session, query_text, limit=limit)
        payload = {
            "query": query_text,
            "count": len(results),
            "files": [query.file_to_dict(session, f, include_tags=False) for f in results],
        }
    return json.dumps(payload, indent=2)


@mcp.tool(name="mediahub_get_file", annotations=READ_ONLY)
def mediahub_get_file(
    path: Annotated[
        str, Field(description="Exact indexed path or SMB URI, e.g. from a prior find_files/list_directory result.", min_length=1)
    ],
) -> str:
    """Get full indexed details for one file by its exact path.

    Includes hashes, size, timestamps, tags, duplicate status, and any
    extracted metadata (EXIF/dimensions for images, duration for audio/video,
    page count for documents, etc.) — everything mediactl knows about the
    file. Use mediahub_find_files first if you only have a partial name.

    Returns:
        JSON FileRecord on success (a flat object — check for a "path" key),
        or {"error": str} if no file is indexed at that exact path. Unlike the
        other tools here, the success shape is not wrapped in an envelope —
        check for the "error" key to distinguish the two.
    """
    with get_readonly_session(_get_db_path()) as session:
        f = query.get_file_by_path(session, path)
        if f is None:
            return _error(f"No indexed file found at path: {path}")
        return json.dumps(query.file_to_dict(session, f), indent=2)


@mcp.tool(name="mediahub_list_directory", annotations=READ_ONLY)
def mediahub_list_directory(
    path: Annotated[str, Field(description="Directory path to list indexed files under.", min_length=1)],
    recursive: Annotated[bool, Field(description="Include files in subdirectories, not just direct children.")] = False,
    limit: Annotated[int, Field(description="Maximum results to return.", ge=1, le=MAX_LIMIT)] = DEFAULT_LIST_LIMIT,
) -> str:
    """List indexed files under a directory, e.g. to answer "what's in this folder".

    Returns:
        JSON: {"path": str, "recursive": bool, "count": int, "files": [FileRecord, ...]}
        Empty "files" list if the directory has no indexed files (it may not
        exist, or may only contain excluded/unindexed files).
    """
    with get_readonly_session(_get_db_path()) as session:
        results = query.list_directory(session, path, recursive=recursive, limit=limit)
        payload = {
            "path": path,
            "recursive": recursive,
            "count": len(results),
            "files": [query.file_to_dict(session, f, include_tags=False) for f in results],
        }
    return json.dumps(payload, indent=2)


@mcp.tool(name="mediahub_find_duplicates", annotations=READ_ONLY)
def mediahub_find_duplicates(
    path: Annotated[str, Field(description="Exact indexed path of a file to find duplicates of.", min_length=1)],
) -> str:
    """Find every indexed file with the same content hash as the given file.

    Includes the file itself in the group when duplicates exist, so
    duplicate_group_size == 1 means the file is unique (no duplicates found),
    not that it was excluded from its own group.

    Returns:
        JSON: {"path": str, "duplicate_group_size": int, "files": [FileRecord, ...]}
        duplicate_group_size is 0 if the path isn't indexed or has no hash yet
        (run `mediactl dedupe` to compute hashes and detect duplicates).
    """
    with get_readonly_session(_get_db_path()) as session:
        results = query.find_duplicates(session, path)
        payload = {
            "path": path,
            "duplicate_group_size": len(results),
            "files": [query.file_to_dict(session, f, include_tags=False) for f in results],
        }
    return json.dumps(payload, indent=2)


@mcp.tool(name="mediahub_stats", annotations=READ_ONLY)
def mediahub_stats() -> str:
    """Summary statistics for the indexed media library: file count, total
    storage, duplicate count/size, and a breakdown by file extension.

    Use this for high-level questions ("how many photos do I have", "how much
    space would dedup free up") rather than iterating individual files.

    Returns:
        JSON: {"total_files": int, "total_size_bytes": int, "duplicate_files": int,
               "duplicate_size_bytes": int, "by_extension": {ext: count, ...}}
    """
    with get_readonly_session(_get_db_path()) as session:
        stats = query.get_stats(session)
    return json.dumps(
        {
            "total_files": stats.total_files,
            "total_size_bytes": stats.total_size_bytes,
            "duplicate_files": stats.duplicate_files,
            "duplicate_size_bytes": stats.duplicate_size_bytes,
            "by_extension": stats.by_extension,
        },
        indent=2,
    )


@mcp.tool(name="mediahub_semantic_search", annotations=READ_ONLY)
def mediahub_semantic_search(
    query_text: Annotated[
        str,
        Field(description="Natural-language question or description to search the knowledge base for.", min_length=1, max_length=300),
    ],
    limit: Annotated[int, Field(description="Maximum results to return.", ge=1, le=MAX_LIMIT)] = 10,
) -> str:
    """Semantic (embedding-based) search over the knowledge base.

    Embeds the query text and retrieves the most similar knowledge records
    (sqlite-vec KNN, cosine similarity). Use this for meaning-based questions
    ("what do I know about the launch") rather than exact filename/topic
    matches. Requires the semantic module to be enabled and configured in
    config.yaml; returns {"error": str} when it is not.

    Returns:
        JSON: {"query": str, "count": int, "results": [{knowledge_id, title,
        similarity}, ...]} sorted by similarity descending. Empty "results" if
        nothing was retrieved (or the knowledge base has no embeddings yet).
    """
    if _embedding_override is not None:
        embedding = _embedding_override
    else:
        try:
            if _cfg is None:
                raise ConfigError(
                    "no config loaded (db path came from --db-path/$MEDIACTL_DB_PATH); "
                    "start mediahub-mcp with --config so the semantic module can be configured"
                )
            embedding = build_providers(_cfg).embedding
        except ConfigError as exc:
            return _error(f"Semantic search unavailable: {exc}")

    # Second guard: the provider builds fine but can still fail at call time —
    # ProviderError when the local model backend is down (Ollama restarted,
    # model not pulled, connection refused), or VecDimensionMismatch when the
    # configured embedding dimension differs from what vec_knowledge stores.
    # Both must surface as a clean JSON error, never an exception out of the tool.
    try:
        vector = embedding.embed([query_text])[0]
        with get_readonly_session(_get_db_path()) as session:
            candidates = _vec_search(session, vector, top_k=limit)
            results = []
            for cand in candidates:
                rec = kquery.get_knowledge_record(session, cand.knowledge_id)
                results.append({
                    "knowledge_id": cand.knowledge_id,
                    "title": rec["title"] if rec is not None else None,
                    "similarity": cand.similarity,
                })
    except (ProviderError, VecDimensionMismatch) as exc:
        return _error(f"Semantic search failed: {exc}")
    return json.dumps({"query": query_text, "count": len(results), "results": results}, indent=2)


@mcp.tool(name="mediahub_get_knowledge_record", annotations=READ_ONLY)
def mediahub_get_knowledge_record(
    knowledge_id: Annotated[
        str, Field(description="Stable knowledge id (e.g. from a semantic_search or find_by_topic result).", min_length=1)
    ],
) -> str:
    """Full detail for one knowledge record: title, description, summary,
    topics, entities, dates, locations, and the files it was derived from.

    Returns:
        JSON record on success (check for a "knowledge_id" key), or
        {"error": str} if no record has that id.
    """
    with get_readonly_session(_get_db_path()) as session:
        rec = kquery.get_knowledge_record(session, knowledge_id)
    if rec is None:
        return _error("No such knowledge record")
    return json.dumps(rec, indent=2)


@mcp.tool(name="mediahub_get_related_files", annotations=READ_ONLY)
def mediahub_get_related_files(
    knowledge_id: Annotated[
        str, Field(description="Stable knowledge id of the record to find related records for.", min_length=1)
    ],
) -> str:
    """Knowledge records related to the given record (via confirmed
    relationships, in either direction), each with its linked files.

    Returns:
        JSON list of {knowledge_id, title, type, confidence, files}. Empty
        list if the record is unknown or has no relationships.
    """
    with get_readonly_session(_get_db_path()) as session:
        related = kquery.get_related_files(session, knowledge_id)
    return json.dumps(related, indent=2)


@mcp.tool(name="mediahub_find_by_entity", annotations=READ_ONLY)
def mediahub_find_by_entity(
    name: Annotated[str, Field(description="Entity name to look up (case-insensitive).", min_length=1)],
    limit: Annotated[int, Field(description="Maximum results to return.", ge=1, le=MAX_LIMIT)] = 50,
) -> str:
    """Find knowledge records linked to a named entity (person, place, event,
    ...), e.g. "what do I know about Alice". Case-insensitive on the name.

    Returns:
        JSON list of {knowledge_id, title, summary}. Empty list if no entity
        by that name is known or it has no linked records.
    """
    with get_readonly_session(_get_db_path()) as session:
        found = kquery.find_by_entity(session, name, limit=limit)
    return json.dumps(found, indent=2)


@mcp.tool(name="mediahub_find_by_topic", annotations=READ_ONLY)
def mediahub_find_by_topic(
    topic: Annotated[str, Field(description="Exact topic string to match (whole element, not substring).", min_length=1)],
    limit: Annotated[int, Field(description="Maximum results to return.", ge=1, le=MAX_LIMIT)] = 50,
) -> str:
    """Find knowledge records tagged with an exact topic (whole-element match —
    "la" does NOT match the topic "launch").

    Returns:
        JSON list of {knowledge_id, title, summary}. Empty list if no record
        carries that topic.
    """
    with get_readonly_session(_get_db_path()) as session:
        found = kquery.find_by_topic(session, topic, limit=limit)
    return json.dumps(found, indent=2)


@mcp.tool(name="mediahub_traverse_knowledge_graph", annotations=READ_ONLY)
def mediahub_traverse_knowledge_graph(
    knowledge_id: Annotated[
        str, Field(description="Stable knowledge id to start the traversal from.", min_length=1)
    ],
    depth: Annotated[int, Field(description="Maximum hops from the start record.", ge=1, le=5)] = 1,
) -> str:
    """Bounded graph traversal from a knowledge record over its relationship
    edges (either direction), e.g. "what is connected to this document".

    Returns:
        JSON: {"nodes": [{knowledge_id, title}], "edges": [{source, target,
        type, confidence}]}. The start record is included in "nodes" when it
        exists; both lists are empty for an unknown start id.
    """
    with get_readonly_session(_get_db_path()) as session:
        graph = kquery.traverse_knowledge_graph(session, knowledge_id, depth=depth)
    return json.dumps(graph, indent=2)


@mcp.tool(name="mediahub_get_knowledge_stats", annotations=READ_ONLY)
def mediahub_get_knowledge_stats() -> str:
    """Summary statistics for the semantic knowledge base: record counts
    (total/active/stale), entity count, relationship count, and distinct topic
    count.

    Returns:
        JSON: {"records": int, "active_records": int, "stale_records": int,
        "entities": int, "relationships": int, "topics": int}
    """
    with get_readonly_session(_get_db_path()) as session:
        stats = kquery.knowledge_stats(session)
    return json.dumps(stats, indent=2)


def _resolve_db_path(args: argparse.Namespace) -> Path:
    global _cfg  # noqa: PLW0603

    if args.db_path:
        return Path(args.db_path)

    env_path = os.environ.get("MEDIACTL_DB_PATH")
    if env_path:
        return Path(env_path)

    from mediactl.config import ConfigError, load_config

    try:
        cfg = load_config(Path(args.config))
    except ConfigError as exc:
        print(f"Config error: {exc}", file=sys.stderr)
        raise SystemExit(1) from exc
    # Keep the loaded Config for tools that need it (mediahub_semantic_search
    # builds model providers from it). Only set when a config file actually
    # loaded — --db-path / $MEDIACTL_DB_PATH leave _cfg as None.
    _cfg = cfg
    return cfg.db_path


def main() -> None:
    """Entry point for the `mediahub-mcp` script."""
    global _db_path  # noqa: PLW0603

    parser = argparse.ArgumentParser(prog="mediahub-mcp", description=__doc__)
    parser.add_argument("--config", "-c", default="config.yaml", help="Path to config.yaml (default: ./config.yaml)")
    parser.add_argument("--db-path", default=None, help="Direct path to mediahub.db, overrides --config")
    parser.add_argument(
        "--transport",
        choices=["stdio", "streamable-http"],
        default=os.environ.get("MEDIACTL_MCP_TRANSPORT", "stdio"),
        help="MCP transport (default: stdio, or $MEDIACTL_MCP_TRANSPORT)",
    )
    parser.add_argument(
        "--host",
        default=os.environ.get("MEDIACTL_MCP_HOST", "127.0.0.1"),
        help="Bind host for --transport streamable-http (default: 127.0.0.1, or $MEDIACTL_MCP_HOST)",
    )
    parser.add_argument(
        "--port",
        type=int,
        default=int(os.environ.get("MEDIACTL_MCP_PORT", "8000")),
        help="Bind port for --transport streamable-http (default: 8000, or $MEDIACTL_MCP_PORT)",
    )
    args = parser.parse_args()

    resolved = _resolve_db_path(args)
    if not resolved.exists():
        print(
            f"mediahub-mcp: index not found at {resolved}. Run `mediactl scan` first, "
            "or point --db-path/--config at the right database.",
            file=sys.stderr,
        )
        raise SystemExit(1)

    _db_path = resolved

    if args.transport == "stdio":
        mcp.run()
    else:
        mcp.run(transport="streamable-http", host=args.host, port=args.port)


if __name__ == "__main__":
    main()
