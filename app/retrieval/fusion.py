"""多路检索结果的 RRF 融合（dense / lexical）。"""

from __future__ import annotations

from dataclasses import replace

from app.retrieval.base import RouteResults, ScoredChunk

RRF_K = 60


def fuse(
    route_results: RouteResults,
    limit: int,
    *,
    dense_weight: float = 1.0,
    lexical_weight: float = 1.0,
) -> list[ScoredChunk]:
    """融合各路由结果，返回统一排序列表。

    - 权重为 0 的路由在融合前排除，不贡献候选或分数；
    - 只有一路实际参与时透传该路有序输出并保留原始分数；
    - 多路参与时使用带权 RRF；同分按 ``(-score, chunk_id)`` 确定性排序；
    - 两路权重均为 0（或均无命中）时返回空列表。
    """
    active: list[tuple[str, list[ScoredChunk], float]] = []
    for route_name, hits in route_results.routes.items():
        if route_name == "dense":
            route_weight = dense_weight
        elif route_name == "lexical":
            route_weight = lexical_weight
        else:
            # 未知路由不做权重裁剪，保持扩展兼容。
            route_weight = 1.0
        if route_weight == 0.0 or not hits:
            continue
        active.append((route_name, list(hits), route_weight))

    if not active:
        return []
    if len(active) == 1:
        return list(active[0][1])[:limit]

    fused_scores: dict[str, float] = {}
    chunks = route_results.all_chunks()
    for _route_name, hits, route_weight in active:
        for rank, hit in enumerate(hits, start=1):
            fused_scores[hit.chunk_id] = fused_scores.get(hit.chunk_id, 0.0) + (
                route_weight / (RRF_K + rank)
            )

    ordered = sorted(fused_scores.items(), key=lambda item: (-item[1], item[0]))[:limit]
    return [replace(chunks[chunk_id], score=score) for chunk_id, score in ordered]
