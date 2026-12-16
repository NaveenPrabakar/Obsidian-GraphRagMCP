"""All Neo4j access: schema, writes, and read queries used by the MCP tools.

Graph model
-----------
(:Note:Chunk)      root of a note (level 0). Stub notes (link targets that have
                   no file yet) are plain (:Note {stub: true}) without :Chunk.
(:Section:Chunk)   one per Markdown heading.
(:Chunk)-[:HAS_CHILD]->(:Section)   root -> child -> descendant hierarchy.
(:Chunk)-[:LINKS_TO {heading, alias}]->(:Note)   Obsidian wikilinks.
"""
from __future__ import annotations

import logging
import time
from typing import Any

from neo4j import Driver, GraphDatabase, ManagedTransaction, RoutingControl
from neo4j_graphrag.indexes import create_fulltext_index, create_vector_index

from vault_graph.config import Settings
from vault_graph.parser import ParsedNote, chunk_id_for, normalize_key

log = logging.getLogger(__name__)

VECTOR_INDEX = "chunk_embeddings"
FULLTEXT_INDEX = "chunk_fulltext"


class GraphStore:
    def __init__(self, settings: Settings) -> None:
        self.settings = settings
        self.database = settings.neo4j_database
        self.driver: Driver = GraphDatabase.driver(
            settings.neo4j_uri,
            auth=(settings.neo4j_user, settings.neo4j_password),
            notifications_min_severity="WARNING",
        )

    def close(self) -> None:
        self.driver.close()

    # ---------- setup ----------

    def wait_until_ready(self, attempts: int = 30, delay: float = 2.0) -> None:
        for attempt in range(1, attempts + 1):
            try:
                self.driver.verify_connectivity()
                return
            except Exception as exc:  # noqa: BLE001 - any connection error means "not ready yet"
                log.info("Waiting for Neo4j (%d/%d): %s", attempt, attempts, exc)
                time.sleep(delay)
        raise RuntimeError("Neo4j did not become reachable in time")

    def ensure_schema(self) -> None:
        statements = [
            "CREATE CONSTRAINT note_key IF NOT EXISTS FOR (n:Note) REQUIRE n.key IS UNIQUE",
            "CREATE CONSTRAINT chunk_id IF NOT EXISTS FOR (c:Chunk) REQUIRE c.id IS UNIQUE",
        ]
        with self.driver.session(database=self.database) as session:
            for statement in statements:
                session.run(statement).consume()
        create_vector_index(
            self.driver,
            VECTOR_INDEX,
            label="Chunk",
            embedding_property="embedding",
            dimensions=self.settings.embedding_dimensions,
            similarity_fn="cosine",
            fail_if_exists=False,
            neo4j_database=self.database,
        )
        create_fulltext_index(
            self.driver,
            FULLTEXT_INDEX,
            label="Chunk",
            node_properties=["heading", "text"],
            fail_if_exists=False,
            neo4j_database=self.database,
        )

    # ---------- writes ----------

    def indexed_notes(self) -> dict[str, str]:
        rows = self._read("MATCH (n:Note) WHERE n.path IS NOT NULL RETURN n.path AS path, n.hash AS hash")
        return {row["path"]: row["hash"] for row in rows}

    def write_note(self, note: ParsedNote, embeddings: list[list[float] | None]) -> None:
        with self.driver.session(database=self.database) as session:
            session.execute_write(_write_note, note, embeddings)

    def delete_notes(self, paths: list[str]) -> None:
        if not paths:
            return
        with self.driver.session(database=self.database) as session:
            session.execute_write(_delete_notes, paths)

    # ---------- reads ----------

    def _read(self, query: str, **params: Any) -> list[dict[str, Any]]:
        records, _, _ = self.driver.execute_query(
            query, parameters_=params, database_=self.database, routing_=RoutingControl.READ
        )
        return [record.data() for record in records]

    def stats(self) -> dict[str, int]:
        row = self._read(
            """
            RETURN
              count { (n:Note) WHERE n.path IS NOT NULL } AS notes,
              count { (:Section) } AS sections,
              count { ()-[:LINKS_TO]->() } AS links,
              count { (n:Note) WHERE n.stub = true } AS unresolved_links
            """
        )
        return row[0]

    def list_notes(self, limit: int) -> list[dict[str, Any]]:
        return self._read(
            """
            MATCH (n:Note) WHERE n.path IS NOT NULL
            RETURN n.title AS title, n.path AS path,
                   coalesce(n.tags, []) AS tags, coalesce(n.aliases, []) AS aliases,
                   count { (n)-[:HAS_CHILD*]->(:Section) } AS sections
            ORDER BY toLower(n.title) LIMIT $limit
            """,
            limit=limit,
        )

    def list_tags(self) -> list[dict[str, Any]]:
        return self._read(
            """
            MATCH (n:Note) WHERE n.path IS NOT NULL
            UNWIND coalesce(n.tags, []) AS tag
            RETURN tag, count(*) AS notes ORDER BY notes DESC, tag
            """
        )

    def notes_by_tag(self, tag: str) -> list[dict[str, Any]]:
        return self._read(
            """
            MATCH (n:Note) WHERE n.path IS NOT NULL AND $tag IN coalesce(n.tags, [])
            RETURN n.title AS title, n.path AS path, n.tags AS tags
            ORDER BY toLower(n.title)
            """,
            tag=tag.lstrip("#").strip().lower(),
        )

    def get_note(self, identifier: str) -> dict[str, Any] | None:
        rows = self._read(
            """
            MATCH (root:Chunk {id: $id})
            OPTIONAL MATCH (root)-[:HAS_CHILD*]->(d:Section)
            WITH root, d ORDER BY d.order
            RETURN root{.id, .heading, .level, .text, .breadcrumb} AS root,
                   root.path AS path,
                   collect(d{.id, .heading, .level, .text}) AS sections
            """,
            id=chunk_id_for(identifier),
        )
        return rows[0] if rows and rows[0]["root"] else None

    def get_descendants(self, identifier: str, max_depth: int | None, snippet_chars: int) -> dict[str, Any] | None:
        chunk_id = chunk_id_for(identifier)
        head = self._read("MATCH (r:Chunk {id: $id}) RETURN r.heading AS heading, r.level AS level", id=chunk_id)
        if not head:
            return None
        rows = self._read(
            """
            MATCH (root:Chunk {id: $id})
            MATCH p = (root)-[:HAS_CHILD*1..]->(d:Section)
            WHERE $max_depth IS NULL OR length(p) <= $max_depth
            RETURN d.id AS id, d.heading AS heading, d.level AS level,
                   length(p) AS depth, nodes(p)[-2].id AS parent_id,
                   left(coalesce(d.text, ''), $snippet) AS snippet
            ORDER BY d.order
            """,
            id=chunk_id,
            max_depth=max_depth,
            snippet=snippet_chars,
        )
        return {"id": chunk_id, "heading": head[0]["heading"], "descendants": rows}

    def get_relationships(self, identifier: str) -> dict[str, Any] | None:
        chunk_id = chunk_id_for(identifier)
        note_key = chunk_id.rpartition("::")[0]
        context = self._read(
            """
            MATCH (n:Chunk {id: $id})
            OPTIONAL MATCH (p:Chunk)-[:HAS_CHILD]->(n)
            OPTIONAL MATCH (n)-[:HAS_CHILD]->(ch:Section)
            WITH n, p, ch ORDER BY ch.order
            RETURN n.heading AS heading, p.id AS parent_id, p.heading AS parent_heading,
                   collect(ch{.id, .heading}) AS children
            """,
            id=chunk_id,
        )
        if not context:
            return None
        outgoing = self._read(
            """
            MATCH (n:Chunk {id: $id})
            MATCH (n)-[:HAS_CHILD*0..]->(c)-[:LINKS_TO]->(t:Note)
            RETURN t.title AS title, t.key AS key, coalesce(t.stub, false) AS unresolved,
                   collect(DISTINCT c.breadcrumb) AS mentioned_in
            ORDER BY title
            """,
            id=chunk_id,
        )
        backlinks = self._read(
            """
            MATCH (t:Note {key: $key})<-[:LINKS_TO]-(c:Chunk)
            MATCH (src:Note)-[:HAS_CHILD*0..]->(c)
            RETURN src.title AS title, src.key AS key,
                   collect(DISTINCT c.breadcrumb) AS mentioned_in
            ORDER BY title
            """,
            key=note_key,
        )
        return {"id": chunk_id, **context[0], "outgoing_links": outgoing, "backlinks": backlinks}


# ---------- transaction functions ----------


def _write_note(tx: ManagedTransaction, note: ParsedNote, embeddings: list[list[float] | None]) -> None:
    root = note.chunks[0]
    tx.run(
        """
        MERGE (n:Note {key: $key})
        SET n:Chunk, n.id = $id, n.path = $path, n.title = $title, n.heading = $title,
            n.level = 0, n.order = 0, n.breadcrumb = $title, n.text = $text,
            n.hash = $hash, n.stub = false, n.embedding = $embedding,
            n.tags = $tags, n.aliases = $aliases, n.alias_keys = $alias_keys
        WITH n
        OPTIONAL MATCH (n)-[:HAS_CHILD*]->(old:Section)
        DETACH DELETE old
        """,
        key=note.key,
        id=root.id,
        path=note.path,
        title=note.title,
        text=root.text,
        hash=note.content_hash,
        embedding=embeddings[0],
        tags=note.tags,
        aliases=note.aliases,
        alias_keys=note.alias_keys,
    ).consume()
    _redirect_alias_stubs(tx, note)
    tx.run("MATCH (:Note {key: $key})-[r:LINKS_TO]->() DELETE r", key=note.key).consume()

    sections = [
        {
            "id": c.id,
            "note_key": note.key,
            "heading": c.heading,
            "level": c.level,
            "order": c.index,
            "text": c.text,
            "breadcrumb": c.breadcrumb,
            "embedding": embeddings[c.index],
        }
        for c in note.chunks[1:]
    ]
    if sections:
        tx.run(
            "UNWIND $rows AS row CREATE (c:Chunk:Section) SET c = row", rows=sections
        ).consume()

    edges = [{"parent": c.parent_id, "child": c.id} for c in note.chunks[1:]]
    if edges:
        tx.run(
            """
            UNWIND $edges AS e
            MATCH (p:Chunk {id: e.parent})
            MATCH (c:Section {id: e.child})
            CREATE (p)-[:HAS_CHILD]->(c)
            """,
            edges=edges,
        ).consume()

    links = [
        {
            "source": c.id,
            "target_key": l.target_key,
            "target_title": l.target_title,
            "heading": l.heading,
            "alias": l.alias,
        }
        for c in note.chunks
        for l in c.links
    ]
    if links:
        tx.run(
            """
            UNWIND $links AS l
            MATCH (src:Chunk {id: l.source})
            OPTIONAL MATCH (direct:Note {key: l.target_key}) WHERE direct.stub = false
            OPTIONAL MATCH (a:Note) WHERE direct IS NULL AND l.target_key IN a.alias_keys
            WITH src, l, coalesce(direct.key, a.key, l.target_key) AS target_key
            MERGE (t:Note {key: target_key})
              ON CREATE SET t.title = l.target_title, t.stub = true
            MERGE (src)-[r:LINKS_TO]->(t)
            SET r.heading = l.heading, r.alias = l.alias
            """,
            links=links,
        ).consume()


def _redirect_alias_stubs(tx: ManagedTransaction, note: ParsedNote) -> None:
    """Links written before this note existed point at stubs named after its aliases; move them here."""
    keys = note.alias_keys
    if not keys:
        return
    tx.run(
        """
        UNWIND $alias_keys AS ak
        MATCH (stub:Note {key: ak, stub: true})<-[r:LINKS_TO]-(src:Chunk)
        MATCH (n:Note {key: $key})
        MERGE (src)-[r2:LINKS_TO]->(n)
        SET r2.heading = r.heading, r2.alias = r.alias
        DELETE r
        """,
        alias_keys=keys,
        key=note.key,
    ).consume()
    tx.run(
        "MATCH (s:Note {stub: true}) WHERE s.key IN $alias_keys AND NOT EXISTS { (s)<-[:LINKS_TO]-() } DELETE s",
        alias_keys=keys,
    ).consume()


def _delete_notes(tx: ManagedTransaction, paths: list[str]) -> None:
    tx.run(
        """
        MATCH (n:Note) WHERE n.path IN $paths
        OPTIONAL MATCH (n)-[:HAS_CHILD*]->(s:Section)
        DETACH DELETE s
        """,
        paths=paths,
    ).consume()
    tx.run(
        "MATCH (n:Note) WHERE n.path IN $paths OPTIONAL MATCH (n)-[r:LINKS_TO]->() DELETE r",
        paths=paths,
    ).consume()
    # Nobody links here: remove entirely.
    tx.run(
        "MATCH (n:Note) WHERE n.path IN $paths AND NOT EXISTS { (n)<-[:LINKS_TO]-() } DETACH DELETE n",
        paths=paths,
    ).consume()
    # Still linked from other notes: keep as an unresolved stub.
    tx.run(
        """
        MATCH (n:Note) WHERE n.path IN $paths
        REMOVE n:Chunk
        REMOVE n.path, n.hash, n.text, n.embedding, n.id, n.heading, n.breadcrumb,
               n.tags, n.aliases, n.alias_keys
        SET n.stub = true
        """,
        paths=paths,
    ).consume()
