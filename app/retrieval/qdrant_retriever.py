"""基于 Qdrant 的稠密向量检索实现。"""

from __future__ import annotations

from app.retrieval.base import Embedder, RouteResults, ScoredChunk
from app.storage.qdrant_store import QdrantStore

DENSE_ROUTE = "dense"


class QdrantRetriever:
    """按配置的 game_id 过滤，返回单路（dense）排序结果。"""

    def __init__(self, store: QdrantStore, embedder: Embedder, game_id: str) -> None:
        self._store = store
        self._embedder = embedder
        self._game_id = game_id

    def retrieve(self, query: str, limit: int) -> RouteResults:
        vector = self._embedder.encode_query(query)
        hits = self._store.query(vector, game_id=self._game_id, limit=limit)
        ordered = sorted(hits, key=lambda hit: hit.score, reverse=True)
        return RouteResults(
            routes={
                DENSE_ROUTE: [
                    ScoredChunk.from_payload(hit.id, hit.score, hit.payload) for hit in ordered
                ]
            }
        )
