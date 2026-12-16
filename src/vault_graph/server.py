from __future__ import annotations

import asyncio
import logging
import threading
from dataclasses import dataclass
from typing import Any

from fastmcp import FastMCP
from starlette.requests import Request
from starlette.responses import JSONResponse

from vault_graph.config import Settings
from vault_graph.embeddings import OpenAIEmbedder
from vault_graph.graph import GraphStore
from vault_graph.ingest import ingest_vault
from vault_graph.retrieval import Retrieval

log = logging.getLogger("vault_graph")

mcp = FastMCP(
    "Obsidian GraphRAG",
    instructions=(
        "Search and explore a personal Markdown/Obsidian vault stored as a knowledge graph. "
        "Typical flow: search_notes to find relevant sections, get_note or get_descendants to read "
        "or explore a note's structure, get_relationships to follow wikilinks and backlinks, "
        "and ask_question for a synthesized answer with sources."
    ),
)


@dataclass
class AppContext:
    settings: Settings
    store: GraphStore
    embedder: OpenAIEmbedder
    retrieval: Retrieval
    ingest_lock: threading.Lock
    rerun_requested: bool = False


_ctx: AppContext | None = None


def get_ctx() -> AppContext:
    if _ctx is None:
        raise RuntimeError("Server is not initialised")
    return _ctx


def _init_context() -> AppContext:
    settings = Settings.from_env()
    store = GraphStore(settings)
    store.wait_until_ready()
    store.ensure_schema()
    embedder = OpenAIEmbedder(settings.embedding_model, settings.embedding_dimensions)
    retrieval = Retrieval(store, embedder, settings.llm_model)
    return AppContext(settings, store, embedder, retrieval, threading.Lock())


def _run_ingest(ctx: AppContext, force: bool) -> dict[str, Any]:
    """Run an ingest. If one is already running, ask it to go around once more when it finishes."""
    if not ctx.ingest_lock.acquire(blocking=False):
        ctx.rerun_requested = True
        return {"status": "queued"}
    try:
        while True:
            ctx.rerun_requested = False
            counts = ingest_vault(ctx.store, ctx.embedder, ctx.settings.vault_path, force=force)
            if not ctx.rerun_requested:
                break
            force = False
        return {"status": "done", **counts, "graph": ctx.store.stats()}
    finally:
        ctx.ingest_lock.release()


def _clamp(value: int, low: int, high: int) -> int:
    return max(low, min(high, value))


def _not_found(identifier: str) -> dict[str, Any]:
    return {"error": f"No note or section found for '{identifier}'. Try search_notes or list_notes first."}


@mcp.tool
async def search_notes(query: str, top_k: int = 5) -> list[dict[str, Any]]:
    """Hybrid (semantic + keyword) search over note sections.

    Returns the best matching sections with their note title, heading path,
    an excerpt, the notes they link to, and a section `id` you can pass to
    get_note, get_descendants or get_relationships.
    """
    ctx = get_ctx()
    return await asyncio.to_thread(ctx.retrieval.search, query, _clamp(top_k, 1, 20))


@mcp.tool
async def list_notes(limit: int = 50) -> list[dict[str, Any]]:
    """List indexed notes (title, path, section count), alphabetically."""
    ctx = get_ctx()
    return await asyncio.to_thread(ctx.store.list_notes, _clamp(limit, 1, 500))


@mcp.tool
async def list_tags() -> list[dict[str, Any]]:
    """List frontmatter tags in the vault with how many notes use each."""
    ctx = get_ctx()
    return await asyncio.to_thread(ctx.store.list_tags)


@mcp.tool
async def notes_by_tag(tag: str) -> list[dict[str, Any]]:
    """List the notes that carry a frontmatter tag (case-insensitive, '#' optional)."""
    ctx = get_ctx()
    return await asyncio.to_thread(ctx.store.notes_by_tag, tag)


@mcp.tool
async def get_note(note: str, max_chars: int = 12000) -> dict[str, Any]:
    """Read a note (by title or path) or a single section (by id such as 'my note::3').

    Returns the full text with headings reconstructed, truncated to max_chars.
    """
    ctx = get_ctx()
    data = await asyncio.to_thread(ctx.store.get_note, note)
    if not data:
        return _not_found(note)
    root = data["root"]
    parts = [root["text"] or ""]
    for section in data["sections"]:
        parts.append(f"{'#' * section['level']} {section['heading']}\n{section['text'] or ''}")
    text = "\n\n".join(p for p in parts if p).strip()
    limit = _clamp(max_chars, 500, 100_000)
    return {
        "id": root["id"],
        "title": root["heading"],
        "path": data["path"],
        "truncated": len(text) > limit,
        "text": text[:limit],
    }


@mcp.tool
async def get_descendants(
    note: str, max_depth: int | None = None, include_snippets: bool = False
) -> dict[str, Any]:
    """Explore the heading hierarchy under a root note (or any section id).

    Each descendant has its depth, parent id and, optionally, a short text snippet.
    Use max_depth=1 to see only direct children.
    """
    ctx = get_ctx()
    snippet = 200 if include_snippets else 0
    depth = None if max_depth is None else _clamp(max_depth, 1, 6)
    data = await asyncio.to_thread(ctx.store.get_descendants, note, depth, snippet)
    return data or _not_found(note)


@mcp.tool
async def get_relationships(note: str) -> dict[str, Any]:
    """Inspect how a note or section connects to the rest of the graph.

    Returns its parent and children in the hierarchy, outgoing wikilinks
    (including unresolved ones) and backlinks from other notes.
    """
    ctx = get_ctx()
    data = await asyncio.to_thread(ctx.store.get_relationships, note)
    return data or _not_found(note)


@mcp.tool
async def ask_question(question: str, top_k: int = 6) -> dict[str, Any]:
    """Answer a question with GraphRAG: hybrid retrieval over the vault, then an LLM answer with sources."""
    ctx = get_ctx()
    return await asyncio.to_thread(ctx.retrieval.ask, question, _clamp(top_k, 1, 20))


@mcp.tool
async def reindex_vault(force: bool = False) -> dict[str, Any]:
    """Re-scan the vault. Only changed, new and deleted notes are processed unless force=True."""
    ctx = get_ctx()
    return await asyncio.to_thread(_run_ingest, ctx, force)


@mcp.custom_route("/reindex", methods=["POST"])
async def reindex_endpoint(request: Request) -> JSONResponse:
    """Called by the file watcher after the vault changes. Only changed notes are processed."""
    ctx = get_ctx()
    token = ctx.settings.reindex_token
    if token and request.headers.get("authorization") != f"Bearer {token}":
        return JSONResponse({"error": "unauthorized"}, status_code=401)
    threading.Thread(target=_background_ingest, args=(ctx,), daemon=True).start()
    return JSONResponse({"status": "accepted"}, status_code=202)


def _background_ingest(ctx: AppContext) -> None:
    try:
        log.info("Startup ingest: %s", _run_ingest(ctx, force=False))
    except Exception:  # noqa: BLE001 - keep the server alive; the error is logged
        log.exception("Startup ingest failed")


def main() -> None:
    global _ctx
    logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(name)s: %(message)s")
    _ctx = _init_context()
    settings = _ctx.settings
    if settings.ingest_on_start:
        threading.Thread(target=_background_ingest, args=(_ctx,), daemon=True).start()
    if settings.mcp_transport == "stdio":
        mcp.run(transport="stdio")
    else:
        mcp.run(transport="http", host=settings.mcp_host, port=settings.mcp_port)


if __name__ == "__main__":
    main()
