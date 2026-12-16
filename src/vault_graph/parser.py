"""Heading-aware Markdown parsing with Obsidian wikilink extraction.

Pure Python (no third-party imports) so it is easy to unit test.

Hierarchy model
---------------
Each note is a root (level 0). Each heading becomes a child of the nearest
preceding heading with a smaller level, or of the root if there is none:

    note
    ├── # A
    │   ├── ## A1
    │   │   └── ### A1a
    │   └── ## A2
    └── # B
"""
from __future__ import annotations

import hashlib
import re
from typing import Any
from dataclasses import dataclass, field
from pathlib import PurePosixPath

import yaml

HEADING_RE = re.compile(r"^ {0,3}(#{1,6})[ \t]+(.+?)(?:[ \t]+#+)?[ \t]*$")
FENCE_RE = re.compile(r"^ {0,3}(`{3,}|~{3,})")
INLINE_CODE_RE = re.compile(r"`[^`\n]*`")
# [[Target]], [[Target#Heading]], [[Target|Alias]], [[Target#Heading|Alias]], ![[Embed]]
WIKILINK_RE = re.compile(r"!?\[\[([^\[\]|#]+)(?:#([^\[\]|]*))?(?:\|([^\[\]]*))?\]\]")


@dataclass(frozen=True)
class Link:
    target_key: str
    target_title: str
    heading: str | None = None
    alias: str | None = None


@dataclass
class Chunk:
    id: str
    index: int
    heading: str
    level: int
    parent_id: str | None
    breadcrumb: str
    text: str = ""
    links: list[Link] = field(default_factory=list)


@dataclass
class ParsedNote:
    key: str
    title: str
    path: str
    content_hash: str
    chunks: list[Chunk]  # chunks[0] is the note root (level 0)
    tags: list[str] = field(default_factory=list)
    aliases: list[str] = field(default_factory=list)

    @property
    def alias_keys(self) -> list[str]:
        keys = {normalize_key(a) for a in self.aliases}
        keys.discard("")
        keys.discard(self.key)
        return sorted(keys)


def normalize_key(name: str) -> str:
    """Obsidian-style note key: last path segment, no .md, case-insensitive."""
    last = name.strip().replace("\\", "/").split("/")[-1].strip()
    if last.lower().endswith(".md"):
        last = last[:-3]
    return last.lower()


def chunk_id_for(identifier: str) -> str:
    """Accept a note name/path or an existing chunk id ('key::3')."""
    ident = identifier.strip()
    if "::" in ident:
        key, _, index = ident.rpartition("::")
        return f"{key.lower()}::{index}"
    return f"{normalize_key(ident)}::0"


def content_hash(data: bytes) -> str:
    return hashlib.sha256(data).hexdigest()


def split_frontmatter(text: str) -> tuple[dict[str, Any], str]:
    """Return (frontmatter dict, body). Invalid or missing frontmatter gives ({}, text)."""
    lines = text.split("\n")
    if lines and lines[0].strip() == "---":
        for i in range(1, len(lines)):
            if lines[i].strip() in ("---", "..."):
                body = "\n".join(lines[i + 1 :])
                try:
                    data = yaml.safe_load("\n".join(lines[1:i]))
                except yaml.YAMLError:
                    data = None
                return (data if isinstance(data, dict) else {}), body
    return {}, text


def strip_frontmatter(text: str) -> str:
    return split_frontmatter(text)[1]


def _as_list(value: Any) -> list[str]:
    if value is None:
        return []
    if isinstance(value, str):
        value = re.split(r"[,\n]", value) if ("," in value or "\n" in value) else value.split()
    if isinstance(value, (list, tuple)):
        return [str(v).strip() for v in value if str(v).strip()]
    return [str(value).strip()]


def frontmatter_tags(meta: dict[str, Any]) -> list[str]:
    raw = meta.get("tags", meta.get("tag"))
    tags = {t.lstrip("#").strip().lower() for t in _as_list(raw)}
    tags.discard("")
    return sorted(tags)


def frontmatter_aliases(meta: dict[str, Any]) -> list[str]:
    raw = meta.get("aliases", meta.get("alias"))
    seen: dict[str, str] = {}
    for alias in _as_list(raw):
        seen.setdefault(alias.lower(), alias)
    return list(seen.values())


def extract_links(line: str) -> list[Link]:
    cleaned = INLINE_CODE_RE.sub("", line)
    links: list[Link] = []
    for match in WIKILINK_RE.finditer(cleaned):
        name, heading, alias = match.group(1), match.group(2), match.group(3)
        key = normalize_key(name)
        if not key:
            continue
        title = name.strip().replace("\\", "/").split("/")[-1]
        if title.lower().endswith(".md"):
            title = title[:-3]
        links.append(
            Link(
                target_key=key,
                target_title=title,
                heading=(heading or "").strip() or None,
                alias=(alias or "").strip() or None,
            )
        )
    return links


def _add_unique(chunk: Chunk, links: list[Link]) -> None:
    seen = {(l.target_key, l.heading) for l in chunk.links}
    for link in links:
        marker = (link.target_key, link.heading)
        if marker not in seen:
            chunk.links.append(link)
            seen.add(marker)


def parse_note(raw: bytes | str, rel_path: str) -> ParsedNote:
    data = raw.encode("utf-8") if isinstance(raw, str) else raw
    text = data.decode("utf-8-sig", errors="replace").replace("\r\n", "\n")
    meta, body = split_frontmatter(text)

    title = PurePosixPath(rel_path).stem
    key = normalize_key(title)

    root = Chunk(id=f"{key}::0", index=0, heading=title, level=0, parent_id=None, breadcrumb=title)
    chunks = [root]
    buffers: list[list[str]] = [[]]
    stack: list[tuple[int, int]] = [(0, 0)]  # (heading level, chunk index)
    current = 0
    fence: str | None = None

    for line in body.split("\n"):
        fence_match = FENCE_RE.match(line)
        if fence:
            buffers[current].append(line)
            closes = fence_match and set(line.strip()) == {fence[0]} and len(line.strip()) >= len(fence)
            if closes:
                fence = None
            continue
        if fence_match:
            fence = fence_match.group(1)
            buffers[current].append(line)
            continue

        heading_match = HEADING_RE.match(line)
        if heading_match:
            level = len(heading_match.group(1))
            heading = heading_match.group(2).strip()
            while stack[-1][0] >= level:
                stack.pop()
            parent = chunks[stack[-1][1]]
            index = len(chunks)
            chunk = Chunk(
                id=f"{key}::{index}",
                index=index,
                heading=heading,
                level=level,
                parent_id=parent.id,
                breadcrumb=f"{parent.breadcrumb} > {heading}",
            )
            chunks.append(chunk)
            buffers.append([])
            stack.append((level, index))
            current = index
            _add_unique(chunk, extract_links(heading))
            continue

        buffers[current].append(line)
        _add_unique(chunks[current], extract_links(line))

    for chunk, lines in zip(chunks, buffers):
        chunk.text = "\n".join(lines).strip()

    return ParsedNote(
        key=key,
        title=title,
        path=rel_path,
        content_hash=content_hash(data),
        chunks=chunks,
        tags=frontmatter_tags(meta),
        aliases=frontmatter_aliases(meta),
    )
