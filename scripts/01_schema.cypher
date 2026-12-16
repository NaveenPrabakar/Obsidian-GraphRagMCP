// 01_schema.cypher
// Constraints and indexes. The app creates these on startup; run by hand only if you
// need to recreate them (for example after dropping an index).
// Run one statement at a time in the Aura Query tab.

CREATE CONSTRAINT note_key IF NOT EXISTS
FOR (n:Note) REQUIRE n.key IS UNIQUE;

CREATE CONSTRAINT chunk_id IF NOT EXISTS
FOR (c:Chunk) REQUIRE c.id IS UNIQUE;

// Vector index. Dimensions must match EMBEDDING_DIMENSIONS (1536 for text-embedding-3-small).
CREATE VECTOR INDEX chunk_embeddings IF NOT EXISTS
FOR (c:Chunk) ON c.embedding
OPTIONS {indexConfig: {
  `vector.dimensions`: 1536,
  `vector.similarity_function`: 'cosine'
}};

// Full-text index over section headings and body text.
CREATE FULLTEXT INDEX chunk_fulltext IF NOT EXISTS
FOR (c:Chunk) ON EACH [c.heading, c.text];

// Check status (state should be ONLINE):
SHOW INDEXES YIELD name, type, state, populationPercent
WHERE name IN ['chunk_embeddings', 'chunk_fulltext'];
