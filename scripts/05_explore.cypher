// 05_explore.cypher
// Browsing and sanity checks. Safe to run any time (read-only).

// Whole graph shape
MATCH (n:Note)-[r:HAS_CHILD|LINKS_TO]->(m) RETURN n, r, m LIMIT 100;

// Most linked-to notes
MATCH (n:Note)<-[:LINKS_TO]-(c:Chunk)
RETURN n.title AS note, count(c) AS backlinks
ORDER BY backlinks DESC LIMIT 10;

// Deepest heading nesting
MATCH p = (:Note)-[:HAS_CHILD*]->(:Section)
RETURN length(p) AS depth, [x IN nodes(p) | x.heading] AS path
ORDER BY depth DESC LIMIT 5;

// Did the embeddings land?
MATCH (c:Chunk) RETURN count(c) AS chunks, count(c.embedding) AS embedded;

// Heading hierarchy of one note (use the lowercase note name)
MATCH (:Note {key: "my note"})-[:HAS_CHILD*]->(s:Section)
RETURN s.level AS level, s.heading AS heading ORDER BY s.order;

// Unresolved links (notes that are linked to but have no file)
MATCH (n:Note {stub: true})<-[:LINKS_TO]-(c:Chunk)
RETURN n.title AS missing_note, count(c) AS times_linked
ORDER BY times_linked DESC;

// Notes with no links in or out
MATCH (n:Note) WHERE n.path IS NOT NULL
  AND NOT EXISTS { (n)<-[:LINKS_TO]-() }
  AND NOT EXISTS { (n)-[:HAS_CHILD*]->(:Chunk)-[:LINKS_TO]->() }
  AND NOT EXISTS { (n)-[:LINKS_TO]->() }
RETURN n.title AS isolated_note ORDER BY n.title;

// Biggest notes by section count
MATCH (n:Note) WHERE n.path IS NOT NULL
RETURN n.title AS note, count { (n)-[:HAS_CHILD*]->(:Section) } AS sections
ORDER BY sections DESC LIMIT 10;

// Sections that are headings only (no text, so no embedding)
MATCH (s:Section) WHERE s.text = ""
RETURN s.breadcrumb AS section LIMIT 25;

// Node counts by label
MATCH (n) RETURN labels(n) AS labels, count(*) AS total ORDER BY total DESC;

// Tags with their note counts
MATCH (n:Note) WHERE n.path IS NOT NULL
UNWIND coalesce(n.tags, []) AS tag
RETURN tag, count(*) AS notes ORDER BY notes DESC;

// Notes that declare aliases
MATCH (n:Note) WHERE size(coalesce(n.aliases, [])) > 0
RETURN n.title AS note, n.aliases AS aliases;
