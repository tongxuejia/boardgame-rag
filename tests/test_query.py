"""问答链路测试：SSE 事件、拒答、prompt 边界与错误处理。"""

from __future__ import annotations

import json
from pathlib import Path

import pytest
from fastapi.testclient import TestClient

from app.main import create_app
from app.retrieval.base import ScoredChunk
from tests.conftest import FakeLLM, FakeRetriever, make_services, make_settings


def _chunk(score: float = 0.9, **overrides) -> ScoredChunk:
    values = {
        "chunk_id": "chunk-1",
        "score": score,
        "text": "由庄家开始游戏，按顺时针方向进行。",
        "game_id": "test-game",
        "section_path": "第一章 游戏准备 > 1.1 起始玩家",
        "page_start": 12,
        "page_end": 13,
        "source_file": "origins/sample.pdf",
        "checksum": "a" * 64,
    }
    values.update(overrides)
    return ScoredChunk(**values)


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


def _client(tmp_path: Path, hits, llm=None):
    services = make_services(tmp_path, llm=llm, retriever=FakeRetriever(hits))
    return TestClient(create_app(services.settings, services)), services


def test_refusal_when_score_below_threshold(tmp_path: Path) -> None:
    llm = FakeLLM(deltas=["不应该出现"])
    client, _ = _client(tmp_path, [_chunk(score=0.1)], llm=llm)
    with client:
        response = client.post("/api/query", json={"question": "怎么计分？"})
    assert response.status_code == 200
    assert response.headers["content-type"].startswith("text/event-stream")
    events = _events(response.text)
    assert [name for name, _ in events] == ["refusal", "done"]
    assert events[0][1]["code"] == "NO_RELEVANT_CONTENT"
    assert "没有找到相关规则" in events[0][1]["message"]
    assert llm.calls == []


def test_refusal_when_no_hits(tmp_path: Path) -> None:
    client, _ = _client(tmp_path, [])
    with client:
        response = client.post("/api/query", json={"question": "无关问题"})
    events = _events(response.text)
    assert events[0][0] == "refusal"


def test_stream_deltas_then_source_and_done(tmp_path: Path) -> None:
    llm = FakeLLM(deltas=["由庄家", "开始。"])
    client, _ = _client(tmp_path, [_chunk()], llm=llm)
    with client:
        response = client.post("/api/query", json={"question": "谁先开始？"})
    events = _events(response.text)
    assert [name for name, _ in events] == ["delta", "delta", "source", "done"]
    assert events[0][1]["text"] + events[1][1]["text"] == "由庄家开始。"
    assert events[2][1]["sources"][0]["page_start"] == 12
    assert events[2][1]["sources"][0]["page_end"] == 13
    assert events[3][1]["request_id"]


def test_prompt_contains_question_and_context_only(tmp_path: Path) -> None:
    llm = FakeLLM(deltas=["回答"])
    client, _ = _client(tmp_path, [_chunk()], llm=llm)
    with client:
        client.post("/api/query", json={"question": "谁先开始？"})
    messages = llm.calls[0]
    assert messages[0]["role"] == "system"
    assert "只能依据 <context>" in messages[0]["content"]
    assert "不得猜测图片" in messages[0]["content"]
    assert "资料库中没有找到相关规则" in messages[0]["content"]
    user = messages[1]["content"]
    assert "<question>\n谁先开始？\n</question>" in user
    assert "由庄家开始游戏，按顺时针方向进行。" in user
    assert "第一章 游戏准备 > 1.1 起始玩家" in user
    assert "第 12-13 页" in user


def test_each_query_is_independent(tmp_path: Path) -> None:
    llm = FakeLLM(deltas=["回答"])
    client, _ = _client(tmp_path, [_chunk()], llm=llm)
    with client:
        client.post("/api/query", json={"question": "第一个问题"})
        client.post("/api/query", json={"question": "第二个问题"})
    second_user = llm.calls[1][1]["content"]
    assert "第二个问题" in second_user
    assert "第一个问题" not in second_user


def test_sources_come_from_chunk_metadata_not_model_text(tmp_path: Path) -> None:
    llm = FakeLLM(deltas=["请参考第 99 页。"])
    client, _ = _client(tmp_path, [_chunk()], llm=llm)
    with client:
        response = client.post("/api/query", json={"question": "在哪一页？"})
    events = _events(response.text)
    source = next(data for name, data in events if name == "source")
    assert source["sources"][0]["page_start"] == 12
    assert source["sources"][0]["page_end"] == 13


def test_llm_refusal_answer_suppresses_sources(tmp_path: Path) -> None:
    llm = FakeLLM(deltas=["资料库中没有找到相关规则，", "无法回答这个问题。"])
    client, _ = _client(tmp_path, [_chunk()], llm=llm)
    with client:
        response = client.post("/api/query", json={"question": "可以上传其它游戏的资料吗？"})
    events = _events(response.text)
    assert [name for name, _ in events] == ["delta", "delta", "refusal", "done"]
    assert events[2][1]["code"] == "NO_RELEVANT_CONTENT"
    assert all(name != "source" for name, _ in events)


def test_llm_refusal_with_extra_text_suppresses_sources(tmp_path: Path) -> None:
    llm = FakeLLM(
        deltas=[
            "资料库中没有找到相关规则，无法回答这个问题。",
            "\n\n（当前资料仅包含《AZUL》的规则内容。）",
        ]
    )
    client, services = _client(tmp_path, [_chunk()], llm=llm)
    with client:
        response = client.post("/api/query", json={"question": "可以上传其它游戏的资料吗？"})
    events = _events(response.text)
    assert [name for name, _ in events] == ["delta", "delta", "refusal", "done"]
    assert events[2][1]["code"] == "NO_RELEVANT_CONTENT"
    assert events[2][1]["message"] == services.settings.refusal_message
    assert all(name != "source" for name, _ in events)


def test_answer_mentioning_refusal_phrase_midway_keeps_sources(tmp_path: Path) -> None:
    llm = FakeLLM(
        deltas=["根据第 12 页，由庄家开始。若资料不足，系统会回答：资料库中没有找到相关规则，无法回答这个问题。"]
    )
    client, _ = _client(tmp_path, [_chunk()], llm=llm)
    with client:
        response = client.post("/api/query", json={"question": "谁先开始？"})
    events = _events(response.text)
    assert any(name == "source" for name, _ in events)


def test_llm_error_emits_only_error(tmp_path: Path) -> None:
    llm = FakeLLM(error=RuntimeError("upstream 500"))
    client, _ = _client(tmp_path, [_chunk()], llm=llm)
    with client:
        response = client.post("/api/query", json={"question": "谁先开始？"})
    assert response.status_code == 200
    events = _events(response.text)
    assert [name for name, _ in events] == ["error"]
    assert "规则" not in json.dumps(events[0][1], ensure_ascii=False)


def test_retrieval_timeout_emits_error(tmp_path: Path) -> None:
    class SlowRetriever:
        def retrieve(self, query, limit):
            import time

            time.sleep(2)
            return FakeRetriever([_chunk()]).retrieve(query, limit)

    services = make_services(tmp_path, retriever=SlowRetriever())
    services.settings.retrieval_timeout_seconds = 0.1
    with TestClient(create_app(services.settings, services)) as client:
        response = client.post("/api/query", json={"question": "谁先开始？"})
    events = _events(response.text)
    assert events[0][0] == "error"
    assert events[0][1]["code"] == "QUERY_TIMEOUT"


def test_empty_question_is_rejected(tmp_path: Path) -> None:
    client, _ = _client(tmp_path, [_chunk()])
    with client:
        response = client.post("/api/query", json={"question": ""})
    assert response.status_code == 422
