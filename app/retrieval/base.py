"""检索类型与接口定义。调用方只依赖本模块，不依赖具体向量库。"""

from __future__ import annotations

from dataclasses import dataclass, field
from typing import Any, Mapping, Protocol, Sequence


@dataclass(frozen=True)
class ScoredChunk:
    """一条检索命中：切块 ID、相关度与可溯源元数据。"""

    chunk_id: str
    score: float
    text: str
    game_id: str
    section_path: str
    page_start: int
    page_end: int
    source_file: str
    checksum: str = ""
    image_refs: tuple[dict[str, Any], ...] = ()

    @classmethod
    def from_payload(cls, chunk_id: str, score: float, payload: Mapping[str, Any]) -> "ScoredChunk":
        return cls(
            chunk_id=chunk_id,
            score=float(score),
            text=str(payload.get("text", "")),
            game_id=str(payload.get("game_id", "")),
            section_path=str(payload.get("section_path", "")),
            page_start=int(payload.get("page_start", 0)),
            page_end=int(payload.get("page_end", 0)),
            source_file=str(payload.get("source_file", "")),
            checksum=str(payload.get("checksum", "")),
            image_refs=tuple(payload.get("image_refs") or ()),
        )


@dataclass(frozen=True)
class RouteResults:
    """按检索路由分组的排序结果。新增路由不改变调用方。"""

    routes: Mapping[str, Sequence[ScoredChunk]] = field(default_factory=dict)

    def best_score(self) -> float:
        scores = [hit.score for hits in self.routes.values() for hit in hits]
        return max(scores) if scores else 0.0

    def dense_best(self, top_k: int) -> float:
        """dense 路自身有序列表前 top_k 条原始分的最大值；无 dense 命中返回 0.0。"""
        dense_hits = self.routes.get("dense", ())
        window = list(dense_hits)[:top_k]
        return max((hit.score for hit in window), default=0.0)

    def all_chunks(self) -> dict[str, ScoredChunk]:
        merged: dict[str, ScoredChunk] = {}
        for hits in self.routes.values():
            for hit in hits:
                merged.setdefault(hit.chunk_id, hit)
        return merged


class Embedder(Protocol):
    """文本向量化接口。"""

    dimension: int

    def encode_documents(self, texts: Sequence[str]) -> list[list[float]]: ...

    def encode_query(self, text: str) -> list[float]: ...


class Retriever(Protocol):
    """检索接口：按路由返回各自排序的命中列表。"""

    def retrieve(self, query: str, limit: int, *, game_id: str) -> RouteResults: ...
