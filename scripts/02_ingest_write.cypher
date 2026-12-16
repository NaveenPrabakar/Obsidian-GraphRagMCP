// 02_ingest_write.cypher
// The write queries the ingester runs for each note, in this order.
// They use parameters ($key, $rows, ...), so they are for reference. The app fills them in.

// 1. Upsert the note root and clear its old sections.
//    $embedding is null when the note has no text before its first heading.
MERGE (n:Note {key: $key})
SET n:Chunk, n.id = $id, n.path = $path, n.title = $title, n.heading = $title,
    n.level = 0, n.order = 0, n.breadcrumb = $title, n.text = $text,
    n.hash = $hash, n.stub = false, n.embedding = $embedding,
    n.tags = $tags, n.aliases = $aliases, n.alias_keys = $alias_keys
WITH n
OPTIONAL MATCH (n)-[:HAS_CHILD*]->(old:Section)
DETACH DELETE old;

// 2. Remove the note's old outgoing links.
MATCH (:Note {key: $key})-[r:LINKS_TO]->() DELETE r;

// 3. Create one Section per heading.
UNWIND $rows AS row
CREATE (c:Chunk:Section)
SET c = row;

// 4. Build the root -> child -> descendant hierarchy.
UNWIND $edges AS e
MATCH (p:Chunk {id: e.parent})
MATCH (c:Section {id: e.child})
CREATE (p)-[:HAS_CHILD]->(c);

// 5. Create wikilink edges. A link resolves to a real note with that name first,
//    then to a note that declares the name as a frontmatter alias, and otherwise
//    to a stub note.
UNWIND $links AS l
MATCH (src:Chunk {id: l.source})
OPTIONAL MATCH (direct:Note {key: l.target_key}) WHERE direct.stub = false
OPTIONAL MATCH (a:Note) WHERE direct IS NULL AND l.target_key IN a.alias_keys
WITH src, l, coalesce(direct.key, a.key, l.target_key) AS target_key
MERGE (t:Note {key: target_key})
  ON CREATE SET t.title = l.target_title, t.stub = true
MERGE (src)-[r:LINKS_TO]->(t)
SET r.heading = l.heading, r.alias = l.alias;

// 6. If this note declares aliases, move links that were written earlier to stub notes
//    named after those aliases onto this note, then remove the empty stubs.
UNWIND $alias_keys AS ak
MATCH (stub:Note {key: ak, stub: true})<-[r:LINKS_TO]-(src:Chunk)
MATCH (n:Note {key: $key})
MERGE (src)-[r2:LINKS_TO]->(n)
SET r2.heading = r.heading, r2.alias = r.alias
DELETE r;

MATCH (s:Note {stub: true}) WHERE s.key IN $alias_keys AND NOT EXISTS { (s)<-[:LINKS_TO]-() }
DELETE s;

// ---- Deleting notes whose files were removed ($paths = list of relative paths) ----

// a. Remove their sections.
MATCH (n:Note) WHERE n.path IN $paths
OPTIONAL MATCH (n)-[:HAS_CHILD*]->(s:Section)
DETACH DELETE s;

// b. Remove their outgoing links.
MATCH (n:Note) WHERE n.path IN $paths
OPTIONAL MATCH (n)-[r:LINKS_TO]->()
DELETE r;

// c. Delete the note entirely if nothing links to it.
MATCH (n:Note) WHERE n.path IN $paths AND NOT EXISTS { (n)<-[:LINKS_TO]-() }
DETACH DELETE n;

// d. Otherwise keep it as an unresolved stub.
MATCH (n:Note) WHERE n.path IN $paths
REMOVE n:Chunk
REMOVE n.path, n.hash, n.text, n.embedding, n.id, n.heading, n.breadcrumb,
       n.tags, n.aliases, n.alias_keys
SET n.stub = true;
