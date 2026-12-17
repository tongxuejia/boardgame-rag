"""混合检索：dense 判定窗口、HybridRetriever 装配、降级、重建钩子与删除联动。"""

from __future__ import annotations

import logging
import uuid

import pytest
from fastapi.testclient import TestClient

from app.ingestion.service import IngestionService
from app.main import create_app
from app.retrieval.base import RouteResults, ScoredChunk
from app.retrieval.fusion import fuse
from app.retrieval.hybrid import HybridRetriever, rebuild_lexical_index
from app.retrieval.lexical import Bm25Index
from app.storage.qdrant_store import ChunkPoint, QdrantStore
from tests.conftest import FakeEmbedder, FakeIndexer, default_game, make_services


def _chunk(chunk_id: str, score: float) -> ScoredChunk:
    return ScoredChunk(
        chunk_id=chunk_id,
        score=score,
        text="text",
        game_id="game-1",
        section_path="第一章",
        page_start=1,
        page_end=1,
        source_file="a.pdf",
    )


def _pid(key: str) -> str:
    """把可读的测试键映射为合法且可预测的 Qdrant UUID。"""
    return str(uuid.uuid5(uuid.NAMESPACE_URL, f"boardgame-rag-test:{key}"))


def _point(chunk_id: str, text: str, game_id: str = "game-1", checksum: str = "abc") -> ChunkPoint:
    return ChunkPoint(
        id=_pid(chunk_id),
        vector=[1.0, 0.0, 0.0],
        payload={
            "text": text,
            "game_id": game_id,
            "section_path": "第一章",
            "page_start": 1,
            "page_end": 1,
            "source_file": "a.pdf",
            "checksum": checksum,
            "image_refs": [],
        },
    )


def _store(tmp_path, chunks: list[tuple[str, str, str]] | None = None) -> QdrantStore:
    store = QdrantStore(tmp_path / "qdrant")
    store.ensure_collection(3)
    if chunks:
        store.upsert([_point(cid, text, game_id) for cid, text, game_id in chunks])
    return store


# ---------- RouteResults.dense_best ----------


def test_dense_best_uses_route_own_top_k_window() -> None:
    # 故意不按分数降序：第 6 条的 0.99 必须落在窗口外。
    results = RouteResults(
        routes={"dense": [_chunk(f"d{index}", score) for index, score in enumerate(
            [0.2, 0.9, 0.5, 0.1, 0.8, 0.99]
        )]}
    )
    assert results.dense_best(5) == pytest.approx(0.9)


def test_dense_best_ignores_lexical_route() -> None:
    results = RouteResults(
        routes={
            "dense": [_chunk("d1", 0.4), _chunk("d2", 0.5)],
            "lexical": [_chunk("l1", 0.99)],
        }
    )
    assert results.dense_best(5) == pytest.approx(0.5)


def test_dense_best_zero_without_dense_hits() -> None:
    only_lexical = RouteResults(routes={"lexical": [_chunk("l1", 0.99)]})
    assert only_lexical.dense_best(5) == 0.0
    assert RouteResults().dense_best(5) == 0.0


# ---------- HybridRetriever 双路 ----------


def test_returns_both_routes(tmp_path) -> None:
    store = _store(tmp_path, [("c1", "起始玩家拿取分數牌", "game-1")])
    index = Bm25Index.rebuild(store.scroll_chunks())
    retriever = HybridRetriever(store, FakeEmbedder(), index, candidate_limit=20)

    results = retriever.retrieve("起始玩家分數牌", 20, game_id="game-1")

    assert set(results.routes) == {"dense", "lexical"}
    assert results.routes["dense"]
    assert [hit.chunk_id for hit in results.routes["lexical"]] == [_pid("c1")]
    store.close()


def test_single_route_still_returns_hits(tmp_path) -> None:
    store = _store(tmp_path, [("c1", "語義命中的規則", "game-1")])
    retriever = HybridRetriever(store, FakeEmbedder(), Bm25Index.rebuild([]))

    results = retriever.retrieve("規則", 20, game_id="game-1")

    assert results.routes["dense"]
    assert results.routes["lexical"] == []
    assert fuse(results, 5)
    store.close()


def test_both_routes_empty_returns_empty(tmp_path) -> None:
    store = _store(tmp_path)
    retriever = HybridRetriever(store, FakeEmbedder(), Bm25Index.rebuild([]))

    results = retriever.retrieve("規則", 20, game_id="game-1")

    assert results.routes["dense"] == []
    assert results.routes["lexical"] == []
    assert fuse(results, 5) == []
    store.close()


class _SpyIndex:
    def __init__(self) -> None:
        self.calls: list[tuple[str, int, str]] = []

    def search(self, query: str, limit: int, game_id: str):
        self.calls.append((query, limit, game_id))
        return []


def test_missing_game_id_skips_lexical_route(tmp_path) -> None:
    store = _store(tmp_path, [("c1", "規則文本", "game-1")])
    index = _SpyIndex()
    retriever = HybridRetriever(store, FakeEmbedder(), index)

    results = retriever.retrieve("規則", 20, game_id="")

    assert index.calls == []
    assert "lexical" not in results.routes
    store.close()


class _BoomIndex:
    def search(self, query: str, limit: int, game_id: str):
        raise RuntimeError("lexical index down")


def test_lexical_failure_degrades_to_dense(tmp_path) -> None:
    store = _store(tmp_path, [("c1", "起始玩家規則", "game-1")])
    retriever = HybridRetriever(store, FakeEmbedder(), _BoomIndex())

    results = retriever.retrieve("起始", 20, game_id="game-1")

    assert "lexical" not in results.routes
    assert [hit.chunk_id for hit in results.routes["dense"]] == [_pid("c1")]
    fused = fuse(results, 5)
    assert [hit.chunk_id for hit in fused] == [_pid("c1")]
    store.close()


# ---------- 写时复制重建与失败语义 ----------


def test_hybrid_rebuild_swaps_to_new_snapshot(tmp_path) -> None:
    store = _store(tmp_path, [("c1", "舊版本起始規則", "game-1")])
    retriever = HybridRetriever(
        store, FakeEmbedder(), Bm25Index.rebuild(store.scroll_chunks())
    )
    assert retriever.retrieve("計分", 20, game_id="game-1").routes["lexical"] == []

    store.upsert([_point("c2", "新版本計分規則", "game-1")])
    retriever.rebuild_index_from_store()

    lexical_hits = retriever.retrieve("計分", 20, game_id="game-1").routes["lexical"]
    assert [hit.chunk_id for hit in lexical_hits] == [_pid("c2")]
    store.close()


class _ExplodingScrollStore:
    def scroll_chunks(self, game_id=None):
        raise RuntimeError("scroll failed")


def test_failed_rebuild_keeps_previous_snapshot(caplog) -> None:
    old_index = Bm25Index.rebuild(
        [
            {
                "id": "old",
                "text": "舊規則文本",
                "section_path": "第一章",
                "low_quality": False,
                "checksum": "abc",
                "game_id": "game-1",
            }
        ]
    )
    retriever = HybridRetriever(_ExplodingScrollStore(), FakeEmbedder(), old_index)

    with pytest.raises(RuntimeError):
        retriever.rebuild_index_from_store()

    with caplog.at_level(logging.ERROR, logger="app.retrieval.hybrid"):
        rebuild_lexical_index(retriever)

    assert retriever.lexical_index is old_index
    assert [hit.chunk_id for hit in retriever.lexical_index.search("規則", 10, "game-1")] == [
        "old"
    ]
    assert any("lexical_index_rebuild_failed" in record.message for record in caplog.records)


# ---------- 入库钩子 ----------


def _ingestion_with_hook(services, hook):
    return IngestionService(
        services.settings,
        services.tasks,
        services.store,
        FakeIndexer(services.store),
        services.executor,
        services.games,
        rebuild_hook=hook,
    )


def test_lexical_index_rebuilt_after_ingestion(tmp_path) -> None:
    services = make_services(tmp_path)
    try:
        game = default_game(services)
        hybrid = HybridRetriever(
            services.store, FakeEmbedder(), Bm25Index.rebuild([])
        )
        services.retriever = hybrid
        services.ingestion = _ingestion_with_hook(
            services, lambda: rebuild_lexical_index(hybrid)
        )

        upload = tmp_path / "upload.pdf"
        upload.write_bytes(b"%PDF-1.4")
        services.tasks.create(
            task_id="task-ingest-1",
            game_id=game.game_id,
            checksum="a" * 64,
            original_name="rules.pdf",
            temp_path=str(upload),
        )

        services.ingestion.process("task-ingest-1")

        assert services.tasks.get("task-ingest-1").status == "success"
        hits = hybrid.lexical_index.search("规则", 10, game.game_id)
        assert len(hits) == 1
    finally:
        services.shutdown()


def test_ingestion_commit_unaffected_by_rebuild_failure(tmp_path) -> None:
    services = make_services(tmp_path)
    try:
        game = default_game(services)

        def boom_hook() -> None:
            raise RuntimeError("rebuild hook boom")

        services.ingestion = _ingestion_with_hook(services, boom_hook)

        upload = tmp_path / "upload.pdf"
        upload.write_bytes(b"%PDF-1.4")
        services.tasks.create(
            task_id="task-ingest-2",
            game_id=game.game_id,
            checksum="b" * 64,
            original_name="rules.pdf",
            temp_path=str(upload),
        )

        services.ingestion.process("task-ingest-2")

        record = services.tasks.get("task-ingest-2")
        assert record.status == "success"
        assert services.store.count_matching(game_id=game.game_id) == 1
    finally:
        services.shutdown()


# ---------- 删除资料钩子（API） ----------


def _document_with_chunk(services, document_id: str, checksum: str, text: str) -> str:
    game = default_game(services)
    services.store.upsert(
        [
            ChunkPoint(
                id=str(uuid.uuid4()),
                vector=[1.0, 0.0, 0.0],
                payload={
                    "text": text,
                    "game_id": game.game_id,
                    "section_path": "第一章",
                    "page_start": 3,
                    "page_end": 3,
                    "source_file": f"origins/{checksum}.pdf",
                    "checksum": checksum,
                    "image_refs": [],
                },
            )
        ]
    )
    services.games.upsert_document(
        document_id=document_id,
        game_id=game.game_id,
        checksum=checksum,
        original_name="rules.pdf",
        source_file=f"origins/{checksum}.pdf",
        chunk_count=1,
    )
    return game.game_id


def test_lexical_index_rebuilt_after_document_delete(tmp_path) -> None:
    services = make_services(tmp_path)
    try:
        game_id = _document_with_chunk(services, "doc-del-1", "delcheck1", "琥珀獨有詞規則")
        hybrid = HybridRetriever(
            services.store,
            FakeEmbedder(),
            Bm25Index.rebuild(services.store.scroll_chunks()),
        )
        services.retriever = hybrid
        assert hybrid.lexical_index.search("琥珀", 10, game_id)

        with TestClient(create_app(services.settings, services)) as client:
            response = client.delete("/api/documents/doc-del-1")

        assert response.status_code == 204
        assert hybrid.lexical_index.search("琥珀", 10, game_id) == []
    finally:
        services.shutdown()


def test_delete_commit_unaffected_by_rebuild_failure(tmp_path) -> None:
    services = make_services(tmp_path)
    try:
        game_id = _document_with_chunk(services, "doc-del-2", "delcheck2", "琥珀獨有詞規則")

        class RebuildBoomRetriever(HybridRetriever):
            def rebuild_index_from_store(self) -> None:
                raise RuntimeError("rebuild after delete boom")

        services.retriever = RebuildBoomRetriever(
            services.store,
            FakeEmbedder(),
            Bm25Index.rebuild(services.store.scroll_chunks()),
        )

        with TestClient(create_app(services.settings, services)) as client:
            response = client.delete("/api/documents/doc-del-2")
            assert response.status_code == 204
            # 断言须在 lifespan 关闭 QdrantLocal 之前完成
            assert services.games.get_document("doc-del-2") is None
            assert services.store.count_matching(game_id=game_id) == 0
    finally:
        services.shutdown()
