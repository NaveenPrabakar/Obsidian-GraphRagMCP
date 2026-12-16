# Obsidian GraphRAG MCP

<p align="center">
  <strong>An MCP server that turns your Obsidian vault into a Neo4j knowledge graph</strong>
</p>

```mermaid
flowchart LR
    A[Markdown vault] --> B[Heading-aware ingest]
    B --> C[Embed and store]
    C --> D[Hybrid GraphRAG search]
    D --> E[MCP tools]

    C --> F[(Neo4j)]
    D --> F
    E --> G[Claude]

    style A fill:#1e293b,stroke:#38bdf8,color:#f8fafc
    style B fill:#1e293b,stroke:#a78bfa,color:#f8fafc
    style C fill:#1e293b,stroke:#34d399,color:#f8fafc
    style D fill:#1e293b,stroke:#fbbf24,color:#f8fafc
    style E fill:#1e293b,stroke:#f472b6,color:#f8fafc
    style F fill:#172554,stroke:#60a5fa,color:#dbeafe
    style G fill:#172554,stroke:#60a5fa,color:#dbeafe
```

## Start here

```mermaid
flowchart TD
    X{Where does Neo4j run?} -->|On this machine| L[docker-compose.yml]
    X -->|Neo4j Aura cloud| A[docker-compose.aura.yml]
    L --> S[MCP server on localhost:8000]
    A --> S
    S --> V[Connect Claude]

    style X fill:#1e293b,stroke:#38bdf8,color:#f8fafc
    style L fill:#172554,stroke:#60a5fa,color:#dbeafe
    style A fill:#172554,stroke:#60a5fa,color:#dbeafe
    style S fill:#1e293b,stroke:#34d399,color:#f8fafc
    style V fill:#1e293b,stroke:#a78bfa,color:#f8fafc
```

### Local Neo4j

```powershell
copy .env.example .env      # set OPENAI_API_KEY, NEO4J_PASSWORD, VAULT_DIR
docker compose up --build -d
docker compose logs -f mcp
```

Neo4j Browser: `http://localhost:7474`

### Neo4j Aura

```powershell
copy .env.example .env      # set OPENAI_API_KEY, VAULT_DIR and the Aura block
docker compose -f docker-compose.aura.yml up --build -d
docker compose -f docker-compose.aura.yml logs -f mcp
```

The MCP endpoint is `http://localhost:8000/mcp` in both cases. `VAULT_DIR` is the vault root, the folder that contains `.obsidian`. It is mounted read-only.

```mermaid
sequenceDiagram
    participant Host
    participant Compose
    participant Server
    participant Neo4j
    participant OpenAI

    Host->>Compose: docker compose up
    Compose->>Server: Start on localhost:8000
    Server->>Neo4j: Create constraints and indexes
    Server->>Server: Scan vault, skip unchanged notes
    Server->>OpenAI: Embed changed sections
    Server->>Neo4j: Write notes, sections, links
    Host->>Server: MCP tool calls
```

## Connect Claude

| Client | How |
|---|---|
| Claude Code | `claude mcp add --scope user --transport http vault http://localhost:8000/mcp` |
| Claude Desktop | Add a stdio proxy to `claude_desktop_config.json` (below) |

Claude Desktop (Settings → Developer → Edit Config), requires Node.js:

```json
{
  "mcpServers": {
    "vault": {
      "command": "npx",
      "args": ["-y", "mcp-remote", "http://localhost:8000/mcp", "--allow-http"]
    }
  }
}
```

Fully quit and reopen Desktop afterwards. Desktop connects to local HTTP servers through a proxy; this setup has not been verified on every version.

## What you can do

| Find | Read | Explore | Ask |
|---|---|---|---|
| `search_notes` | `get_note` | `get_descendants` | `ask_question` |
| `list_notes` | | `get_relationships` | |
| | | `reindex_vault` | |

```mermaid
mindmap
  root((Vault tools))
    Find
      Hybrid search
      List notes
    Read
      Whole note
      One section
    Explore
      Heading tree
      Wikilinks
      Backlinks
    Ask
      GraphRAG answer
      Sources
    Maintain
      Reindex
      Force re-embed
```

Section ids look like `my note::3` and come back from search results. Pass them to `get_note`, `get_descendants` or `get_relationships`.

Example prompts:

- "List the notes in my vault."
- "Search my vault for `<topic>`."
- "Show the heading structure of `<note>`, top level only."
- "What links to `<note>`, and what does it link to?"
- "Based on my notes, what do I know about `<topic>`?"

## Graph model

```mermaid
flowchart TD
    N[Note - root] -->|HAS_CHILD| H1[Section H1]
    N -->|HAS_CHILD| H1b[Section H1]
    H1 -->|HAS_CHILD| H2[Section H2]
    H2 -->|HAS_CHILD| H3[Section H3]
    H2 -.->|LINKS_TO| T[Other note]
    N -.->|LINKS_TO| U[Stub note]

    style N fill:#1e293b,stroke:#38bdf8,color:#f8fafc
    style H1 fill:#1e293b,stroke:#a78bfa,color:#f8fafc
    style H1b fill:#1e293b,stroke:#a78bfa,color:#f8fafc
    style H2 fill:#1e293b,stroke:#a78bfa,color:#f8fafc
    style H3 fill:#1e293b,stroke:#a78bfa,color:#f8fafc
    style T fill:#172554,stroke:#60a5fa,color:#dbeafe
    style U fill:#172554,stroke:#fb7185,color:#fecaca
```

- Each note is a root. Each heading is a child of the nearest shallower heading, so the tree is root → child → descendant.
- Text before the first heading belongs to the root.
- Wikilinks (`[[Note]]`, `[[Note#Heading|alias]]`, `![[Embed]]`) become `LINKS_TO` edges from the section that contains them. Links inside code blocks and inline code are ignored.
- A link to a note that does not exist yet creates a stub note. It resolves automatically once the file appears.
- Every section is embedded with its heading path as a prefix, for example `Note > H1 > H2`. Heading-only sections stay in the tree but are not embedded.
- Indexes: vector `chunk_embeddings` and full-text `chunk_fulltext` on `:Chunk`.

## Retrieval

```mermaid
flowchart LR
    Q[Question] --> E[Embed query]
    E --> V[Vector search]
    Q --> K[Full-text search]
    V --> M[Merge and rank]
    K --> M
    M --> C[Add note, parent section, linked notes]
    C --> R[search_notes result]
    C --> L[LLM answer]
    L --> O[ask_question result with sources]

    style Q fill:#1e293b,stroke:#38bdf8,color:#f8fafc
    style E fill:#1e293b,stroke:#a78bfa,color:#f8fafc
    style V fill:#172554,stroke:#60a5fa,color:#dbeafe
    style K fill:#172554,stroke:#60a5fa,color:#dbeafe
    style M fill:#1e293b,stroke:#fbbf24,color:#f8fafc
    style C fill:#1e293b,stroke:#34d399,color:#f8fafc
    style R fill:#1e293b,stroke:#f472b6,color:#f8fafc
    style L fill:#1e293b,stroke:#a78bfa,color:#f8fafc
    style O fill:#1e293b,stroke:#f472b6,color:#f8fafc
```

Built on the official `neo4j-graphrag` package (`HybridCypherRetriever` and `GraphRAG`) and the official Neo4j Python driver.

## Configuration

| Setting | Purpose |
|---|---|
| `OPENAI_API_KEY` | Embeddings and answers. Required |
| `VAULT_DIR` | Host path to the vault root. Used by Compose |
| `NEO4J_URI` | Neo4j address. Compose sets it for the local container; set it yourself for Aura |
| `NEO4J_USER` | Default `neo4j`. Aura may use the instance id |
| `NEO4J_PASSWORD` | Required. Wrap it in single quotes in `.env` |
| `NEO4J_DATABASE` | Default `neo4j` |
| `EMBEDDING_MODEL` | Default `text-embedding-3-small` |
| `EMBEDDING_DIMENSIONS` | Default `1536` |
| `LLM_MODEL` | Answer model. Default `gpt-4o-mini` |
| `INGEST_ON_START` | Index the vault when the server starts. Default `true` |
| `MCP_PORT` | Host port. Default `8000` |

If you change `EMBEDDING_MODEL` or `EMBEDDING_DIMENSIONS` on an existing database, drop the `chunk_embeddings` index and run `reindex_vault` with `force=true`.

The OpenAI key can also come from your Windows environment variables. Compose reads it from the shell that runs it, so open a new terminal after saving the variable.

## Troubleshooting

| Symptom | Fix |
|---|---|
| `Unauthorized` from Neo4j | Check username and password. On Aura, try the instance id as `NEO4J_USER`. Reset the password in the console if it was lost |
| OpenAI `401 Incorrect API key` | The key is usually cut off. Run `docker compose exec mcp sh -c 'echo ${#OPENAI_API_KEY}'`; a project key is well over 100 characters |
| Value in `.env` looks wrong | Put each setting on one line and wrap passwords in single quotes |
| `claude` not recognized | Add `C:\Users\<you>\.local\bin` to PATH and open a new terminal |
| Server can't reach Neo4j on Aura | Resume the instance in the console. Free instances pause when idle |
| "Cartesian product" notices in logs | Harmless. Current code hides info-level notices |

## Safety

```mermaid
flowchart LR
    V[(Your vault)] -.read-only mount.-> S[MCP server]
    S --> N[(Neo4j graph)]
    S --> O[OpenAI API]

    style V fill:#1e293b,stroke:#34d399,color:#f8fafc
    style S fill:#1e293b,stroke:#a78bfa,color:#f8fafc
    style N fill:#172554,stroke:#60a5fa,color:#dbeafe
    style O fill:#1e293b,stroke:#fbbf24,color:#f8fafc
```

- The vault is mounted read-only. The server never edits your notes.
- Section text is sent to OpenAI for embeddings. `ask_question` also sends the retrieved excerpts to the answer model.
- The MCP endpoint has no authentication. Keep it on `localhost` and do not expose port 8000 to a network.
- Secrets live in `.env`, which is git-ignored.

## Limitations

- Notes resolve by filename, like Obsidian's shortest-path links. Two files with the same name in different folders collide, and the second is skipped with a warning.
- Frontmatter is stripped, not indexed. Frontmatter `aliases` are not used to resolve links.
- Very long sections are truncated to about 12,000 characters for embedding. The full text is still stored.
- The parser has unit tests (`pip install -e .[dev]` then `pytest`). The Neo4j and OpenAI paths are exercised by running the stack.

## Status

```mermaid
flowchart LR
    DONE[Implemented] --> NEXT[Next]
    DONE --> I[Incremental ingest]
    DONE --> H[Hybrid search]
    DONE --> T[Seven MCP tools]
    DONE --> D[Docker and Aura]
    NEXT --> A[Frontmatter aliases]
    NEXT --> W[File watching]

    style DONE fill:#1e293b,stroke:#34d399,color:#f8fafc
    style NEXT fill:#1e293b,stroke:#fbbf24,color:#f8fafc
    style I fill:#172554,stroke:#60a5fa,color:#dbeafe
    style H fill:#172554,stroke:#60a5fa,color:#dbeafe
    style T fill:#172554,stroke:#60a5fa,color:#dbeafe
    style D fill:#172554,stroke:#60a5fa,color:#dbeafe
    style A fill:#1e293b,stroke:#fb7185,color:#f8fafc
    style W fill:#1e293b,stroke:#fb7185,color:#f8fafc
```
