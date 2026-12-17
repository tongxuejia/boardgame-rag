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


def test_weight_zero_route_excluded_matches_single_route() -> None:
    dense_hits = [_chunk("a", 0.8), _chunk("b", 0.5)]
    results = RouteResults(
        routes={"dense": dense_hits, "lexical": [_chunk("c", 9.0)]}
    )

    fused = fuse(results, limit=5, lexical_weight=0.0)

    assert [hit.chunk_id for hit in fused] == ["a", "b"]
    assert fused[0].score == 0.8
    assert fused[1].score == 0.5


def test_weights_shift_order() -> None:
    results = RouteResults(
        routes={
            "dense": [_chunk("d1", 0.8), _chunk("d2", 0.5)],
            "lexical": [_chunk("l1", 3.0)],
        }
    )

    equal = fuse(results, limit=5)
    boosted = fuse(results, limit=5, lexical_weight=3.0)

    # 等权时 rank1 同分按 chunk_id 升序，d1 在 l1 前；加大字面权重后 l1 反超。
    assert [hit.chunk_id for hit in equal][:2] == ["d1", "l1"]
    assert boosted[0].chunk_id == "l1"


def test_equal_weights_unchanged_from_default() -> None:
    results = RouteResults(
        routes={
            "dense": [_chunk("a", 0.8), _chunk("b", 0.5)],
            "lexical": [_chunk("b", 3.0), _chunk("c", 2.0)],
        }
    )

    default = fuse(results, limit=5)
    explicit = fuse(results, limit=5, dense_weight=1.0, lexical_weight=1.0)

    assert [(hit.chunk_id, hit.score) for hit in default] == [
        (hit.chunk_id, hit.score) for hit in explicit
    ]


def test_both_weights_zero_returns_empty() -> None:
    results = RouteResults(
        routes={"dense": [_chunk("a", 0.8)], "lexical": [_chunk("b", 1.0)]}
    )
    assert fuse(results, limit=5, dense_weight=0.0, lexical_weight=0.0) == []


def test_fuse_tie_break_by_chunk_id() -> None:
    results = RouteResults(
        routes={"dense": [_chunk("b", 0.9)], "lexical": [_chunk("a", 2.0)]}
    )
    fused = fuse(results, limit=5)
    assert [hit.chunk_id for hit in fused] == ["a", "b"]


def test_fusion_output_limited_to_top_k() -> None:
    # 两路各返回 20 条候选，top_k=5 时融合输出必须恰好 5 条且按融合分降序。
    dense = [_chunk(f"d{i:02d}", 0.9 - i * 0.01) for i in range(20)]
    lexical = [_chunk(f"l{i:02d}", 5.0 - i * 0.1) for i in range(20)]
    fused = fuse(RouteResults(routes={"dense": dense, "lexical": lexical}), limit=5)
    assert len(fused) == 5
    scores = [hit.score for hit in fused]
    assert scores == sorted(scores, reverse=True)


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
