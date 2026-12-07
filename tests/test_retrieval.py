"""检索接口、融合与可替换性测试。"""

from __future__ import annotations

import uuid
from pathlib import Path

from app.retrieval.base import RouteResults, ScoredChunk
from app.retrieval.fusion import fuse
from app.retrieval.qdrant_retriever import QdrantRetriever
from app.storage.qdrant_store import ChunkPoint, QdrantStore


class FakeEmbedder:
    dimension = 3

    def encode_documents(self, texts):
        return [[1.0, 0.0, 0.0] for _ in texts]

    def encode_query(self, text):
        return [1.0, 0.0, 0.0]


def _chunk(chunk_id: str, score: float) -> ScoredChunk:
    return ScoredChunk(
        chunk_id=chunk_id,
        score=score,
        text="text",
        game_id="test-game",
        section_path="第一章",
        page_start=1,
        page_end=1,
        source_file="a.pdf",
    )


def test_fusion_single_route_keeps_scores() -> None:
    results = RouteResults(routes={"dense": [_chunk("a", 0.8), _chunk("b", 0.5)]})
    fused = fuse(results, limit=5)
    assert [hit.chunk_id for hit in fused] == ["a", "b"]
    assert fused[0].score == 0.8


def test_fusion_two_routes_deduplicates() -> None:
    results = RouteResults(
        routes={
            "dense": [_chunk("a", 0.8), _chunk("b", 0.5)],
            "bm25": [_chunk("b", 3.0), _chunk("c", 2.0)],
        }
    )
    fused = fuse(results, limit=5)
    ids = [hit.chunk_id for hit in fused]
    assert set(ids) == {"a", "b", "c"}
    assert len(ids) == len(set(ids))


def test_qdrant_retriever_uses_embedder_and_filters_game(tmp_path: Path) -> None:
    store = QdrantStore(tmp_path / "qdrant")
    store.ensure_collection(3)
    point_id = str(uuid.uuid4())
    store.upsert(
        [
            ChunkPoint(
                id=point_id,
                vector=[1.0, 0.0, 0.0],
                payload={
                    "text": "规则正文",
                    "game_id": "test-game",
                    "section_path": "第一章",
                    "page_start": 2,
                    "page_end": 2,
                    "source_file": "a.pdf",
                    "checksum": "abc",
                    "image_refs": [],
                },
            )
        ]
    )

    retriever = QdrantRetriever(store, FakeEmbedder())
    results = retriever.retrieve("怎么开始", limit=5, game_id="test-game")
    hits = results.routes["dense"]
    assert len(hits) == 1
    assert hits[0].section_path == "第一章"
    assert hits[0].page_start == 2

    other = retriever.retrieve("怎么开始", limit=5, game_id="other-game")
    assert other.routes["dense"] == []
    store.close()


def test_two_games_are_isolated_in_retrieval(tmp_path: Path) -> None:
    store = QdrantStore(tmp_path / "qdrant")
    store.ensure_collection(3)
    store.upsert(
        [
            ChunkPoint(
                id=str(uuid.uuid4()),
                vector=[1.0, 0.0, 0.0],
                payload={**_payload("甲游戏规则"), "game_id": "game-a"},
            ),
            ChunkPoint(
                id=str(uuid.uuid4()),
                vector=[1.0, 0.0, 0.0],
                payload={**_payload("乙游戏规则"), "game_id": "game-b"},
            ),
        ]
    )
    retriever = QdrantRetriever(store, FakeEmbedder())

    hits_a = retriever.retrieve("规则", limit=5, game_id="game-a").routes["dense"]
    hits_b = retriever.retrieve("规则", limit=5, game_id="game-b").routes["dense"]
    assert [hit.text for hit in hits_a] == ["甲游戏规则"]
    assert [hit.text for hit in hits_b] == ["乙游戏规则"]
    store.close()


def _payload(text: str) -> dict:
    return {
        "text": text,
        "section_path": "第一章",
        "page_start": 1,
        "page_end": 1,
        "source_file": "a.pdf",
        "checksum": "abc",
        "image_refs": [],
    }
