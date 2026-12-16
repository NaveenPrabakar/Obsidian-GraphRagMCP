// 04_search.cypher
// Search queries. search_notes and ask_question run vector and full-text together
// through neo4j-graphrag's HybridCypherRetriever. These show the pieces by hand.

// ---- Vector search with your own question (Aura's built-in embedding function) ----
// This puts your OpenAI key in the query. Use it for testing only and do not save it.
WITH genai.vector.encode(
  "how do I handle database backups",
  "OpenAI",
  {token: "<your OpenAI key>", model: "text-embedding-3-small"}
) AS embedding
CALL db.index.vector.queryNodes('chunk_embeddings', 5, embedding) YIELD node, score
MATCH (root:Note)-[:HAS_CHILD*0..]->(node)
RETURN root.title AS note, node.breadcrumb AS section, score, left(node.text, 200) AS excerpt
ORDER BY score DESC;

// ---- Sections similar to one you already have (no key needed) ----
MATCH (seed:Chunk {id: "my note::3"})
CALL db.index.vector.queryNodes('chunk_embeddings', 6, seed.embedding) YIELD node, score
WHERE node <> seed
MATCH (root:Note)-[:HAS_CHILD*0..]->(node)
RETURN root.title AS note, node.breadcrumb AS section, score, left(node.text, 200) AS excerpt
ORDER BY score DESC;

// ---- Full-text (keyword) search ----
CALL db.index.fulltext.queryNodes('chunk_fulltext', 'backup') YIELD node, score
RETURN node.breadcrumb AS section, score
ORDER BY score DESC LIMIT 10;

// ---- The enrichment query the retriever runs on every hit ----
// `node` and `score` come from the vector/full-text lookup.
MATCH (root:Note)-[:HAS_CHILD*0..]->(node)
OPTIONAL MATCH (parent:Chunk)-[:HAS_CHILD]->(node)
OPTIONAL MATCH (node)-[:LINKS_TO]->(linked:Note)
WITH node, score, root, parent, collect(DISTINCT linked.title) AS links
RETURN node.id AS id, node.heading AS heading, node.breadcrumb AS breadcrumb,
       node.text AS text, root.title AS note, root.path AS path,
       parent.heading AS parent_heading, links, score
ORDER BY score DESC;
