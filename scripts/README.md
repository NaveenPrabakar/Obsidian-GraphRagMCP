# Cypher scripts

Run these in the Neo4j Aura Query tab (or Neo4j Browser). Run one statement at a time.

| File | What it holds |
|---|---|
| `01_schema.cypher` | Constraints, vector index, full-text index |
| `02_ingest_write.cypher` | The write queries the ingester runs (parameterised, for reference) |
| `03_mcp_tools.cypher` | The read query behind each MCP tool |
| `04_search.cypher` | Vector, full-text and hybrid enrichment queries |
| `05_explore.cypher` | Read-only browsing and sanity checks |
| `99_maintenance.cypher` | Wipe, drop indexes, clean up stubs (destructive) |

Queries with `$id`, `$key` and similar are parameterised. To try them by hand, replace the parameter with a literal, such as `"my note::0"`. Note ids are the lowercase note name plus `::0`.
