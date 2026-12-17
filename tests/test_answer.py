"""问答链路混合检索改造：候选深度、dense 判定窗口与字面路故障降级。"""

from __future__ import annotations

import asyncio
import json
import logging
import uuid
from pathlib import Path

import pytest
from fastapi.testclient import TestClient

from app.answer import _retrieve
from app.main import create_app
from app.retrieval.base import RouteResults, ScoredChunk
from app.retrieval.hybrid import HybridRetriever
from app.retrieval.lexical import Bm25Index
from app.storage.qdrant_store import ChunkPoint
from tests.conftest import FakeLLM, default_game, make_services


def _chunk(score: float, chunk_id: str = "c1") -> ScoredChunk:
    return ScoredChunk(
        chunk_id=chunk_id,
        score=score,
        text="规则正文",
        game_id="game-1",
        section_path="第一章",
        page_start=1,
        page_end=1,
        source_file="a.pdf",
    )


class ScriptedRoutesRetriever:
    def __init__(self, routes: dict[str, list[ScoredChunk]]) -> None:
        self.routes = routes
        self.calls: list[dict] = []

    def retrieve(self, query: str, limit: int, *, game_id: str) -> RouteResults:
        self.calls.append({"query": query, "limit": limit, "game_id": game_id})
        return RouteResults(routes={name: list(hits) for name, hits in self.routes.items()})


def _events(response_text: str) -> list[tuple[str, dict]]:
    events = []
    for block in response_text.strip().split("\n\n"):
        lines = block.splitlines()
        if len(lines) < 2:
            continue
        event = lines[0].removeprefix("event: ")
        data = json.loads(lines[1].removeprefix("data: "))
        events.append((event, data))
    return events


def test_candidate_depth_passed_to_retriever(tmp_path: Path) -> None:
    services = make_services(
        tmp_path,
        retriever=ScriptedRoutesRetriever({"dense": [_chunk(0.9)]}),
        llm=FakeLLM(deltas=["可以回答"]),
    )
    try:
        with TestClient(create_app(services.settings, services)) as client:
            response = client.post("/api/query", json={"question": "起始玩家是谁？"})

        assert response.status_code == 200
        assert services.retriever.calls[0]["limit"] == 20
        assert (
            services.retriever.calls[0]["limit"]
            == services.settings.retrieval_candidate_limit
        )
    finally:
        services.shutdown()


def test_retrieval_complete_log_records_route_counts(tmp_path: Path, caplog) -> None:
    services = make_services(
        tmp_path,
        retriever=ScriptedRoutesRetriever(
            {"dense": [_chunk(0.9, "d1")], "lexical": [_chunk(5.0, "l1"), _chunk(4.0, "l2")]}
        ),
        llm=FakeLLM(deltas=["可以回答"]),
    )
    try:
        game = default_game(services)
        retrieval = asyncio.run(_retrieve(services, "起始玩家是谁？", game.game_id))
        assert retrieval.route_counts == {"dense": 1, "lexical": 2}

        with caplog.at_level(logging.INFO, logger="app.answer"):
            with TestClient(create_app(services.settings, services)) as client:
                response = client.post("/api/query", json={"question": "起始玩家是谁？"})
        assert response.status_code == 200
        record = next(
            r for r in caplog.records if getattr(r, "event", "") == "retrieval_complete"
        )
        assert record.route_counts == {"dense": 1, "lexical": 2}
        assert len(record.top_chunks) <= 3

        # JSON lines formatter 有字段白名单，须确认新字段真正落盘而非只存在于 LogRecord。
        from app.logging_setup import JsonFormatter

        payload = json.loads(JsonFormatter().format(record))
        assert payload["route_counts"] == {"dense": 1, "lexical": 2}
        assert len(payload["top_chunks"]) <= 3
    finally:
        services.shutdown()


def test_refusal_uses_dense_window_score_not_fused(tmp_path: Path) -> None:
    dense = [_chunk(0.30 - index * 0.01, f"d{index}") for index in range(5)]
    lexical = [_chunk(5.0, "lex-1")]
    services = make_services(
        tmp_path,
        retriever=ScriptedRoutesRetriever({"dense": dense, "lexical": lexical}),
        llm=FakeLLM(deltas=["不应出现"]),
    )
    services.settings.similarity_threshold = 0.39
    try:
        game = default_game(services)
        retrieval = asyncio.run(_retrieve(services, "起始玩家拿多少分？", game.game_id))
        # 判定分必须是 dense 路前 top_k 原始分最大值，而不是融合后的 RRF 分。
        assert retrieval.best_score == pytest.approx(0.30)

        with TestClient(create_app(services.settings, services)) as client:
            response = client.post("/api/query", json={"question": "起始玩家拿多少分？"})
        events = _events(response.text)
        assert [name for name, _ in events] == ["game", "refusal", "done"]
    finally:
        services.shutdown()


def test_dense_best_uses_only_first_top_k(tmp_path: Path) -> None:
    # 第 6 条 dense 分 0.99，但 dense 路自身窗口只有前 5。
    dense = [
        _chunk(0.30, "d0"),
        _chunk(0.29, "d1"),
        _chunk(0.28, "d2"),
        _chunk(0.27, "d3"),
        _chunk(0.26, "d4"),
        _chunk(0.99, "d5"),
    ]
    services = make_services(
        tmp_path,
        retriever=ScriptedRoutesRetriever({"dense": dense}),
        llm=FakeLLM(deltas=["不应出现"]),
    )
    services.settings.similarity_threshold = 0.39
    try:
        game = default_game(services)
        retrieval = asyncio.run(_retrieve(services, "問題", game.game_id))
        assert retrieval.best_score == pytest.approx(0.30)

        with TestClient(create_app(services.settings, services)) as client:
            response = client.post("/api/query", json={"question": "問題"})
        events = _events(response.text)
        assert [name for name, _ in events] == ["game", "refusal", "done"]
    finally:
        services.shutdown()


class _BoomLexicalIndex:
    def search(self, query: str, limit: int, game_id: str):
        raise RuntimeError("lexical route unavailable")


def test_lexical_failure_with_empty_dense_falls_back_to_refusal(tmp_path: Path) -> None:
    services = make_services(tmp_path, llm=FakeLLM(deltas=["不應出現"]))
    try:
        game = default_game(services)
        services.retriever = HybridRetriever(
            services.store, services.embedder, _BoomLexicalIndex()
        )

        retrieval = asyncio.run(_retrieve(services, "完全無關的問題", game.game_id))
        assert retrieval.chunks == []
        assert retrieval.best_score == 0.0

        with TestClient(create_app(services.settings, services)) as client:
            response = client.post("/api/query", json={"question": "完全無關的問題"})
        events = _events(response.text)
        assert [name for name, _ in events] == ["game", "refusal", "done"]
    finally:
        services.shutdown()


def test_lexical_route_error_degrades_to_dense_answer(tmp_path: Path) -> None:
    services = make_services(tmp_path, llm=FakeLLM(deltas=["可以回答"]))
    try:
        game = default_game(services)
        services.store.upsert(
            [
                ChunkPoint(
                    id=str(uuid.uuid4()),
                    vector=[1.0, 0.0, 0.0],
                    payload={
                        "text": "起始玩家由最高分數牌玩家擔任。",
                        "game_id": game.game_id,
                        "section_path": "第一章",
                        "page_start": 2,
                        "page_end": 2,
                        "source_file": "origins/rules.pdf",
                        "checksum": "c" * 64,
                        "image_refs": [],
                    },
                )
            ]
        )
        services.retriever = HybridRetriever(
            services.store, services.embedder, _BoomLexicalIndex()
        )

        with TestClient(create_app(services.settings, services)) as client:
            response = client.post("/api/query", json={"question": "谁是起始玩家？"})

        events = _events(response.text)
        names = [name for name, _ in events]
        assert "error" not in names
        assert "delta" in names
        assert "source" in names
        source_event = next(data for name, data in events if name == "source")
        assert source_event["sources"][0]["page_start"] == 2
    finally:
        services.shutdown()
