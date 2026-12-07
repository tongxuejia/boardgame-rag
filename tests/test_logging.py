"""JSON lines 日志与 request_id 贯穿测试。"""

from __future__ import annotations

import json
from pathlib import Path

from fastapi.testclient import TestClient

from app.main import create_app
from app.retrieval.base import ScoredChunk
from tests.conftest import FakeLLM, FakeRetriever, default_game, make_services


def _chunk() -> ScoredChunk:
    return ScoredChunk(
        chunk_id="chunk-log",
        score=0.9,
        text="由庄家开始。",
        game_id="test-game",
        section_path="第一章",
        page_start=1,
        page_end=1,
        source_file="origins/a.pdf",
        checksum="a" * 64,
    )


def test_query_logs_share_request_id(tmp_path: Path) -> None:
    services = make_services(tmp_path, retriever=FakeRetriever([_chunk()]), llm=FakeLLM(["答"]))
    with TestClient(create_app(services.settings, services)) as client:
        response = client.post(
            "/api/query",
            json={"question": "谁先开始？"},
            headers={"X-Request-ID": "req-test-1"},
        )
        assert response.headers["X-Request-ID"] == "req-test-1"

    log_path = services.settings.logs_dir / "app.jsonl"
    records = [
        json.loads(line)
        for line in log_path.read_text(encoding="utf-8").splitlines()
        if line.strip()
    ]
    mine = [record for record in records if record.get("request_id") == "req-test-1"]
    events = {record.get("event") for record in mine}
    assert {"query_start", "retrieval_complete", "first_delta", "answer_complete", "http_request"} <= events
    assert all(record["level"] for record in mine)


def test_upload_logs_use_same_request_id(tmp_path: Path) -> None:
    services = make_services(tmp_path)
    game = default_game(services)
    with TestClient(create_app(services.settings, services)) as client:
        client.post(
            "/api/uploads",
            files={"file": ("rules.pdf", b"%PDF-1.4\n%test", "application/pdf")},
            data={"game_id": game.game_id},
            headers={"X-Request-ID": "req-upload-1"},
        )
        import time

        deadline = time.time() + 5
        while time.time() < deadline:
            records = [
                json.loads(line)
                for line in (services.settings.logs_dir / "app.jsonl")
                .read_text(encoding="utf-8")
                .splitlines()
                if line.strip()
            ]
            if any(r.get("event") == "chunks_indexed" for r in records):
                break
            time.sleep(0.05)

    events = {
        record.get("event")
        for record in records
        if record.get("request_id") == "req-upload-1"
    }
    assert {"upload_accepted", "task_started", "chunks_indexed"} <= events
