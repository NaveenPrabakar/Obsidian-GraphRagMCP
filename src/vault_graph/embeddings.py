from __future__ import annotations

from neo4j_graphrag.embeddings.base import Embedder
from openai import OpenAI

MAX_EMBED_CHARS = 12_000  # keeps each input well under the model's token limit
BATCH_SIZE = 32


class OpenAIEmbedder(Embedder):
    """OpenAI embeddings usable by neo4j-graphrag retrievers and by the ingester."""

    def __init__(self, model: str, dimensions: int) -> None:
        super().__init__()
        self._model = model
        self._dimensions = dimensions
        self._client = OpenAI(max_retries=5)

    @property
    def embedding_model_name(self) -> str:
        return self._model

    def _create(self, texts: list[str]) -> list[list[float]]:
        kwargs: dict = {"model": self._model, "input": [t[:MAX_EMBED_CHARS] for t in texts]}
        if self._model.startswith("text-embedding-3"):
            kwargs["dimensions"] = self._dimensions
        response = self._client.embeddings.create(**kwargs)
        return [item.embedding for item in response.data]

    def embed_query(self, text: str) -> list[float]:
        return self._create([text])[0]

    def embed_many(self, texts: list[str]) -> list[list[float]]:
        vectors: list[list[float]] = []
        for start in range(0, len(texts), BATCH_SIZE):
            vectors.extend(self._create(texts[start : start + BATCH_SIZE]))
        return vectors
