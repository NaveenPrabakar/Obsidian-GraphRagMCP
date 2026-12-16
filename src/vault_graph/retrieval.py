from __future__ import annotations

from typing import Any

import neo4j
from neo4j_graphrag.generation import GraphRAG, RagTemplate
from neo4j_graphrag.llm import OpenAILLM
from neo4j_graphrag.retrievers import HybridCypherRetriever
from neo4j_graphrag.types import RetrieverResultItem

from vault_graph.embeddings import OpenAIEmbedder
from vault_graph.graph import FULLTEXT_INDEX, VECTOR_INDEX, GraphStore

# Runs after the hybrid (vector + full-text) lookup. `node` and `score` are provided.
# For every hit we add its note, parent section and the notes it links to.
RETRIEVAL_QUERY = """
MATCH (root:Note)-[:HAS_CHILD*0..]->(node)
OPTIONAL MATCH (parent:Chunk)-[:HAS_CHILD]->(node)
OPTIONAL MATCH (node)-[:LINKS_TO]->(linked:Note)
WITH node, score, root, parent, collect(DISTINCT linked.title) AS links
RETURN node.id AS id, node.heading AS heading, node.breadcrumb AS breadcrumb,
       node.text AS text, root.title AS note, root.path AS path,
       parent.heading AS parent_heading, links, score
ORDER BY score DESC
"""

SYSTEM_INSTRUCTIONS = (
    "You answer questions using excerpts from the user's personal Markdown notes. "
    "Use only the provided context. If the context does not contain the answer, say so. "
    "Mention the note titles you relied on."
)

ANSWER_TEMPLATE = """Context (note excerpts):
{context}

Examples:
{examples}

Question:
{query_text}

Answer:
"""


def _format_record(record: neo4j.Record) -> RetrieverResultItem:
    content = f"[{record['breadcrumb']}]\n{record['text'] or ''}"
    if record["links"]:
        content += f"\n(links to: {', '.join(record['links'])})"
    metadata = {
        key: record[key]
        for key in ("id", "note", "path", "heading", "parent_heading", "links", "score")
    }
    return RetrieverResultItem(content=content, metadata=metadata)


class Retrieval:
    def __init__(self, store: GraphStore, embedder: OpenAIEmbedder, llm_model: str) -> None:
        self._retriever = HybridCypherRetriever(
            driver=store.driver,
            vector_index_name=VECTOR_INDEX,
            fulltext_index_name=FULLTEXT_INDEX,
            retrieval_query=RETRIEVAL_QUERY,
            embedder=embedder,
            result_formatter=_format_record,
            neo4j_database=store.database,
        )
        self._rag = GraphRAG(
            retriever=self._retriever,
            llm=OpenAILLM(model_name=llm_model, model_params={"temperature": 0}),
            prompt_template=RagTemplate(
                template=ANSWER_TEMPLATE,
                system_instructions=SYSTEM_INSTRUCTIONS,
            ),
        )

    def search(self, query: str, top_k: int) -> list[dict[str, Any]]:
        result = self._retriever.search(query_text=query, top_k=top_k)
        hits = []
        for item in result.items:
            meta = dict(item.metadata or {})
            text = item.content
            hits.append({**meta, "excerpt": text[:700]})
        return hits

    def ask(self, question: str, top_k: int) -> dict[str, Any]:
        result = self._rag.search(
            query_text=question,
            retriever_config={"top_k": top_k},
            return_context=True,
        )
        sources = [dict(item.metadata or {}) for item in (result.retriever_result.items if result.retriever_result else [])]
        return {"answer": result.answer, "sources": sources}
