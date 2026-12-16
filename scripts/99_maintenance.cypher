// 99_maintenance.cypher
// Destructive. Read each statement before running it.

// Wipe the whole graph (nodes and relationships). Indexes and constraints stay.
// Then call reindex_vault (or restart the container) to rebuild.
MATCH (n) DETACH DELETE n;

// Drop the indexes (needed if you change EMBEDDING_MODEL or EMBEDDING_DIMENSIONS).
// After this, restart the server so it recreates them, then run reindex_vault with force=true.
DROP INDEX chunk_embeddings IF EXISTS;
DROP INDEX chunk_fulltext IF EXISTS;

// Remove stub notes that nothing links to any more.
MATCH (n:Note {stub: true}) WHERE NOT EXISTS { (n)<-[:LINKS_TO]-() }
DELETE n;

// Delete a single note and its sections by file path.
MATCH (n:Note {path: "folder/My Note.md"})
OPTIONAL MATCH (n)-[:HAS_CHILD*]->(s:Section)
DETACH DELETE s, n;
