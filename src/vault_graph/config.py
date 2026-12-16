from __future__ import annotations

import os
from dataclasses import dataclass
from pathlib import Path


def _env_bool(name: str, default: bool) -> bool:
    value = os.getenv(name)
    if value is None:
        return default
    return value.strip().lower() in {"1", "true", "yes", "on"}


@dataclass(frozen=True)
class Settings:
    neo4j_uri: str
    neo4j_user: str
    neo4j_password: str
    neo4j_database: str
    embedding_model: str
    embedding_dimensions: int
    llm_model: str
    vault_path: Path
    ingest_on_start: bool
    mcp_transport: str
    mcp_host: str
    mcp_port: int
    reindex_token: str | None

    @classmethod
    def from_env(cls) -> "Settings":
        password = os.getenv("NEO4J_PASSWORD")
        if not password:
            raise RuntimeError("NEO4J_PASSWORD is not set")
        if not os.getenv("OPENAI_API_KEY"):
            raise RuntimeError("OPENAI_API_KEY is not set")
        return cls(
            neo4j_uri=os.getenv("NEO4J_URI", "bolt://localhost:7687"),
            neo4j_user=os.getenv("NEO4J_USER", "neo4j"),
            neo4j_password=password,
            neo4j_database=os.getenv("NEO4J_DATABASE", "neo4j"),
            embedding_model=os.getenv("EMBEDDING_MODEL", "text-embedding-3-small"),
            embedding_dimensions=int(os.getenv("EMBEDDING_DIMENSIONS", "1536")),
            llm_model=os.getenv("LLM_MODEL", "gpt-4o-mini"),
            vault_path=Path(os.getenv("VAULT_PATH", "/vault")),
            ingest_on_start=_env_bool("INGEST_ON_START", True),
            mcp_transport=os.getenv("MCP_TRANSPORT", "http"),
            mcp_host=os.getenv("MCP_HOST", "0.0.0.0"),
            mcp_port=int(os.getenv("MCP_PORT", "8000")),
            reindex_token=os.getenv("REINDEX_TOKEN") or None,
        )
