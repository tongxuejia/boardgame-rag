"""多路检索结果的融合。本期只有 dense 一路，后续接入 BM25/RRF 时调用方不变。"""

from __future__ import annotations

from dataclasses import replace

from app.retrieval.base import RouteResults, ScoredChunk

RRF_K = 60


def fuse(route_results: RouteResults, limit: int) -> list[ScoredChunk]:
    """融合各路由结果，返回统一排序列表。

    单路由时保持原始相似度分数（阈值判定依赖它）；多路由时使用 RRF 融合排名。
    """
    active = [hits for hits in route_results.routes.values() if hits]
    if not active:
        return []
    if len(active) == 1:
        return list(active[0])[:limit]

    fused_scores: dict[str, float] = {}
    chunks = route_results.all_chunks()
    for hits in active:
        for rank, hit in enumerate(hits, start=1):
            fused_scores[hit.chunk_id] = fused_scores.get(hit.chunk_id, 0.0) + 1.0 / (RRF_K + rank)

    ordered = sorted(fused_scores.items(), key=lambda item: item[1], reverse=True)[:limit]
    return [replace(chunks[chunk_id], score=score) for chunk_id, score in ordered]
