"""Qdrant 本地模式封装。业务代码只通过 Retriever 接口使用本模块。"""

from __future__ import annotations

from dataclasses import dataclass, field
from pathlib import Path
from typing import Any, Iterable, Sequence

from qdrant_client import QdrantClient
from qdrant_client.models import (
    Distance,
    FieldCondition,
    Filter,
    MatchValue,
    PointStruct,
    VectorParams,
)

COLLECTION_NAME = "rule_chunks"
DENSE_VECTOR_NAME = "dense"


@dataclass(frozen=True)
class ChunkPoint:
    """待写入 Qdrant 的切块。"""

    id: str
    vector: Sequence[float]
    payload: dict[str, Any] = field(default_factory=dict)


@dataclass(frozen=True)
class RawHit:
    """Qdrant 返回的原始命中。"""

    id: str
    score: float
    payload: dict[str, Any]


class QdrantStore:
    """Qdrant 本地模式的薄封装：建集合、写入、按来源删除、向量查询。"""

    def __init__(self, path: str | Path, collection_name: str = COLLECTION_NAME) -> None:
        self._collection = collection_name
        self._client = QdrantClient(path=str(path))

    @property
    def collection_name(self) -> str:
        return self._collection

    def ensure_collection(self, vector_size: int) -> None:
        """集合不存在时创建；已存在则保持原样。"""
        if self._client.collection_exists(self._collection):
            return
        self._client.create_collection(
            collection_name=self._collection,
            vectors_config={
                DENSE_VECTOR_NAME: VectorParams(size=vector_size, distance=Distance.COSINE)
            },
        )

    def upsert(self, points: Iterable[ChunkPoint]) -> None:
        point_list = list(points)
        if not point_list:
            return
        self._client.upsert(
            collection_name=self._collection,
            points=[
                PointStruct(
                    id=point.id,
                    vector={DENSE_VECTOR_NAME: list(point.vector)},
                    payload=point.payload,
                )
                for point in point_list
            ],
        )

    def delete_by_game_checksum(self, game_id: str, checksum: str) -> None:
        """删除某游戏下某份资料的全部切块，不影响同游戏其他资料。"""
        self._client.delete(
            collection_name=self._collection,
            points_selector=Filter(
                must=[
                    FieldCondition(key="game_id", match=MatchValue(value=game_id)),
                    FieldCondition(key="checksum", match=MatchValue(value=checksum)),
                ]
            ),
            wait=True,
        )

    def delete_by_source(self, source_file: str) -> None:
        self._client.delete(
            collection_name=self._collection,
            points_selector=Filter(
                must=[FieldCondition(key="source_file", match=MatchValue(value=source_file))]
            ),
            wait=True,
        )

    def query(
        self,
        vector: Sequence[float],
        *,
        game_id: str,
        limit: int,
    ) -> list[RawHit]:
        """按游戏检索，查询级排除低质量切块；排除后无候选时回退返回该游戏的低质量切块。"""
        hits = self._query(vector, game_id=game_id, limit=limit, exclude_low_quality=True)
        if hits:
            return hits
        return self._query(vector, game_id=game_id, limit=limit, exclude_low_quality=False)

    def _query(
        self,
        vector: Sequence[float],
        *,
        game_id: str,
        limit: int,
        exclude_low_quality: bool,
    ) -> list[RawHit]:
        query_filter = Filter(
            must=[FieldCondition(key="game_id", match=MatchValue(value=game_id))],
            # 没有该字段的既有切块不会被 must_not 命中，照常参与检索。
            must_not=(
                [FieldCondition(key="low_quality", match=MatchValue(value=True))]
                if exclude_low_quality
                else None
            ),
        )
        response = self._client.query_points(
            collection_name=self._collection,
            query=list(vector),
            using=DENSE_VECTOR_NAME,
            query_filter=query_filter,
            limit=limit,
            with_payload=True,
        )
        return [
            RawHit(id=str(point.id), score=float(point.score), payload=dict(point.payload or {}))
            for point in response.points
        ]

    def scroll_chunks(
        self, game_id: str | None = None, *, batch_size: int = 256
    ) -> list[dict[str, Any]]:
        """只读分页读取切块；game_id 为 None 时读全库。"""
        scroll_filter = None
        if game_id is not None:
            scroll_filter = Filter(
                must=[FieldCondition(key="game_id", match=MatchValue(value=game_id))]
            )
        rows: list[dict[str, Any]] = []
        offset = None
        while True:
            points, offset = self._client.scroll(
                collection_name=self._collection,
                scroll_filter=scroll_filter,
                limit=batch_size,
                offset=offset,
                with_payload=True,
                with_vectors=False,
            )
            for point in points:
                payload = dict(point.payload or {})
                rows.append(
                    {
                        "id": str(point.id),
                        "text": str(payload.get("text", "")),
                        "section_path": str(payload.get("section_path", "")),
                        "low_quality": bool(payload.get("low_quality", False)),
                        "checksum": str(payload.get("checksum", "")),
                        "game_id": str(payload.get("game_id", "")),
                    }
                )
            if offset is None:
                break
        return rows

    def count(self) -> int:
        return int(self._client.count(collection_name=self._collection, exact=True).count)

    def count_matching(self, *, game_id: str, checksum: str | None = None) -> int:
        must = [FieldCondition(key="game_id", match=MatchValue(value=game_id))]
        if checksum is not None:
            must.append(FieldCondition(key="checksum", match=MatchValue(value=checksum)))
        return int(
            self._client.count(
                collection_name=self._collection,
                count_filter=Filter(must=must),
                exact=True,
            ).count
        )

    def close(self) -> None:
        self._client.close()
