"""混合检索器：dense 向量路 + lexical BM25 路，含故障降级与写时复制重建。"""

from __future__ import annotations

import logging
from typing import Any

from app.retrieval.base import RouteResults
from app.retrieval.lexical import Bm25Index
from app.retrieval.qdrant_retriever import DENSE_ROUTE, QdrantRetriever

logger = logging.getLogger("app.retrieval.hybrid")

LEXICAL_ROUTE = "lexical"


class HybridRetriever:
    def __init__(
        self,
        store: Any,
        embedder: Any,
        lexical_index: Bm25Index,
        *,
        candidate_limit: int = 20,
        dense_weight: float = 1.0,
        lexical_weight: float = 1.0,
    ) -> None:
        self._store = store
        self._embedder = embedder
        self._dense = QdrantRetriever(store, embedder)
        self._index = lexical_index
        self.candidate_limit = candidate_limit
        self.dense_weight = dense_weight
        self.lexical_weight = lexical_weight

    @property
    def lexical_index(self) -> Bm25Index:
        return self._index

    def retrieve(self, query: str, limit: int, *, game_id: str) -> RouteResults:
        routes: dict[str, list] = {}

        dense_results = self._dense.retrieve(query, limit, game_id=game_id)
        if DENSE_ROUTE in dense_results.routes:
            routes[DENSE_ROUTE] = list(dense_results.routes[DENSE_ROUTE])

        # 未解析游戏或字面权重为 0 时不调用字面路，避免跨游戏候选与无效开销。
        if game_id and self.lexical_weight != 0.0:
            try:
                routes[LEXICAL_ROUTE] = self._index.search(query, limit, game_id)
            except Exception:  # noqa: BLE001
                logger.exception(
                    "lexical_route_failed",
                    extra={
                        "event": "lexical_route_failed",
                        "game_id": game_id,
                        "query_preview": query[:50],
                    },
                )

        return RouteResults(routes=routes)

    def rebuild_index_from_store(self) -> None:
        """从库内全量滚动读取并构建完整新索引，成功后整体替换引用。

        构建过程中异常会直接抛出且不替换 ``self._index``，调用方（钩子）负责记录。
        """
        rows = self._store.scroll_chunks()
        new_index = Bm25Index.rebuild(rows)
        self._index = new_index


def rebuild_lexical_index(retriever: Any) -> None:
    """触发全量重建并吞掉重建异常（调用方主操作已提交，不得被重建拖垮）。

    未装配词法索引能力的 retriever（如测试替身或纯 dense 装配）直接跳过。
    """
    rebuild = getattr(retriever, "rebuild_index_from_store", None)
    if not callable(rebuild):
        return
    try:
        rebuild()
    except Exception:  # noqa: BLE001
        logger.exception(
            "lexical_index_rebuild_failed",
            extra={"event": "lexical_index_rebuild_failed"},
        )
