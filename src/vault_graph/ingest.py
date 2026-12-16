from __future__ import annotations

import logging
from pathlib import Path

from vault_graph.embeddings import OpenAIEmbedder
from vault_graph.graph import GraphStore
from vault_graph.parser import ParsedNote, content_hash, normalize_key, parse_note

log = logging.getLogger(__name__)

NOTES_PER_BATCH = 25
SKIP_DIRS = {".obsidian", ".git", ".trash", "node_modules"}


def discover_markdown(vault: Path) -> list[Path]:
    files = []
    for path in vault.rglob("*.md"):
        relative_parts = path.relative_to(vault).parts
        if any(part in SKIP_DIRS or part.startswith(".") for part in relative_parts[:-1]):
            continue
        files.append(path)
    return sorted(files)


def _embedding_text(note: ParsedNote, index: int) -> str | None:
    chunk = note.chunks[index]
    if not chunk.text:
        return None  # heading-only chunks stay in the hierarchy but are not embedded
    return f"{chunk.breadcrumb}\n\n{chunk.text}"


def _embed_note_batch(notes: list[ParsedNote], embedder: OpenAIEmbedder) -> list[list[list[float] | None]]:
    texts: list[str] = []
    slots: list[tuple[int, int]] = []
    for n, note in enumerate(notes):
        for c in range(len(note.chunks)):
            text = _embedding_text(note, c)
            if text:
                texts.append(text)
                slots.append((n, c))
    vectors = embedder.embed_many(texts) if texts else []
    result: list[list[list[float] | None]] = [[None] * len(note.chunks) for note in notes]
    for (n, c), vector in zip(slots, vectors):
        result[n][c] = vector
    return result


def ingest_vault(store: GraphStore, embedder: OpenAIEmbedder, vault: Path, force: bool = False) -> dict[str, int]:
    if not vault.is_dir():
        raise FileNotFoundError(f"Vault path does not exist or is not a directory: {vault}")

    existing = store.indexed_notes()
    current_paths: set[str] = set()
    seen_keys: dict[str, str] = {}
    to_parse: list[tuple[str, bytes]] = []
    unchanged = skipped_duplicates = 0

    for path in discover_markdown(vault):
        rel = path.relative_to(vault).as_posix()
        key = normalize_key(path.stem)
        if key in seen_keys:
            log.warning("Skipping %s: note name collides with %s (wikilinks resolve by name)", rel, seen_keys[key])
            skipped_duplicates += 1
            continue
        seen_keys[key] = rel
        current_paths.add(rel)
        data = path.read_bytes()
        if not force and existing.get(rel) == content_hash(data):
            unchanged += 1
            continue
        to_parse.append((rel, data))

    removed = sorted(set(existing) - current_paths)
    store.delete_notes(removed)

    written = 0
    for start in range(0, len(to_parse), NOTES_PER_BATCH):
        batch = [parse_note(data, rel) for rel, data in to_parse[start : start + NOTES_PER_BATCH]]
        embeddings = _embed_note_batch(batch, embedder)
        for note, vectors in zip(batch, embeddings):
            store.write_note(note, vectors)
            written += 1
        log.info("Ingested %d/%d notes", written, len(to_parse))

    return {
        "written": written,
        "unchanged": unchanged,
        "removed": len(removed),
        "skipped_duplicate_names": skipped_duplicates,
    }
