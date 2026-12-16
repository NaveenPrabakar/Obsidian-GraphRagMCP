// 03_mcp_tools.cypher
// The read queries behind each MCP tool.
// Ids: a note id is "<lowercase note name>::0"; a section id is "<note>::<n>".
// In the Aura Query tab, replace $id / $key with literals, e.g. "my note::0".

// ---- list_notes ----
MATCH (n:Note) WHERE n.path IS NOT NULL
RETURN n.title AS title, n.path AS path,
       coalesce(n.tags, []) AS tags, coalesce(n.aliases, []) AS aliases,
       count { (n)-[:HAS_CHILD*]->(:Section) } AS sections
ORDER BY toLower(n.title) LIMIT 50;

// ---- list_tags ----
MATCH (n:Note) WHERE n.path IS NOT NULL
UNWIND coalesce(n.tags, []) AS tag
RETURN tag, count(*) AS notes ORDER BY notes DESC, tag;

// ---- notes_by_tag ($tag lowercase, without '#') ----
MATCH (n:Note) WHERE n.path IS NOT NULL AND $tag IN coalesce(n.tags, [])
RETURN n.title AS title, n.path AS path, n.tags AS tags
ORDER BY toLower(n.title);

// ---- get_note (note or section) ----
MATCH (root:Chunk {id: $id})
OPTIONAL MATCH (root)-[:HAS_CHILD*]->(d:Section)
WITH root, d ORDER BY d.order
RETURN root{.id, .heading, .level, .text, .breadcrumb} AS root,
       root.path AS path,
       collect(d{.id, .heading, .level, .text}) AS sections;

// ---- get_descendants ($max_depth may be null; $snippet = characters of text to include) ----
MATCH (root:Chunk {id: $id})
MATCH p = (root)-[:HAS_CHILD*1..]->(d:Section)
WHERE $max_depth IS NULL OR length(p) <= $max_depth
RETURN d.id AS id, d.heading AS heading, d.level AS level,
       length(p) AS depth, nodes(p)[-2].id AS parent_id,
       left(coalesce(d.text, ''), $snippet) AS snippet
ORDER BY d.order;

// ---- get_relationships: hierarchy context ----
MATCH (n:Chunk {id: $id})
OPTIONAL MATCH (p:Chunk)-[:HAS_CHILD]->(n)
OPTIONAL MATCH (n)-[:HAS_CHILD]->(ch:Section)
WITH n, p, ch ORDER BY ch.order
RETURN n.heading AS heading, p.id AS parent_id, p.heading AS parent_heading,
       collect(ch{.id, .heading}) AS children;

// ---- get_relationships: outgoing wikilinks ----
MATCH (n:Chunk {id: $id})
MATCH (n)-[:HAS_CHILD*0..]->(c)-[:LINKS_TO]->(t:Note)
RETURN t.title AS title, t.key AS key, coalesce(t.stub, false) AS unresolved,
       collect(DISTINCT c.breadcrumb) AS mentioned_in
ORDER BY title;

// ---- get_relationships: backlinks ($key = lowercase note name) ----
MATCH (t:Note {key: $key})<-[:LINKS_TO]-(c:Chunk)
MATCH (src:Note)-[:HAS_CHILD*0..]->(c)
RETURN src.title AS title, src.key AS key,
       collect(DISTINCT c.breadcrumb) AS mentioned_in
ORDER BY title;

// ---- reindex_vault: graph stats ----
RETURN
  count { (n:Note) WHERE n.path IS NOT NULL } AS notes,
  count { (:Section) } AS sections,
  count { ()-[:LINKS_TO]->() } AS links,
  count { (n:Note) WHERE n.stub = true } AS unresolved_links;

// ---- Used to skip unchanged notes on re-index ----
MATCH (n:Note) WHERE n.path IS NOT NULL
RETURN n.path AS path, n.hash AS hash;
