// 02_ingest_write.cypher
// The write queries the ingester runs for each note, in this order.
// They use parameters ($key, $rows, ...), so they are for reference. The app fills them in.

// 1. Upsert the note root and clear its old sections.
//    $embedding is null when the note has no text before its first heading.
MERGE (n:Note {key: $key})
SET n:Chunk, n.id = $id, n.path = $path, n.title = $title, n.heading = $title,
    n.level = 0, n.order = 0, n.breadcrumb = $title, n.text = $text,
    n.hash = $hash, n.stub = false, n.embedding = $embedding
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

// 5. Create wikilink edges. Targets that do not exist yet become stub notes.
UNWIND $links AS l
MATCH (src:Chunk {id: l.source})
MERGE (t:Note {key: l.target_key})
  ON CREATE SET t.title = l.target_title, t.stub = true
MERGE (src)-[r:LINKS_TO]->(t)
SET r.heading = l.heading, r.alias = l.alias;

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
REMOVE n.path, n.hash, n.text, n.embedding, n.id, n.heading, n.breadcrumb
SET n.stub = true;
