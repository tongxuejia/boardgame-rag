"""Qdrant 本地模式封装测试：写入-查询-删除往返。"""

from __future__ import annotations

import uuid
from pathlib import Path

import pytest

from app.storage.qdrant_store import ChunkPoint, QdrantStore


def _payload(text: str, game_id: str = "test-game") -> dict:
    return {
        "text": text,
        "game_id": game_id,
        "section_path": "第一章 > 1.1 设置",
        "page_start": 1,
        "page_end": 1,
        "source_file": "abc.pdf",
        "checksum": "abc",
        "image_refs": [],
    }


@pytest.fixture
def store(tmp_path: Path):
    qdrant = QdrantStore(tmp_path / "qdrant")
    qdrant.ensure_collection(3)
    yield qdrant
    qdrant.close()


def test_upsert_query_delete_roundtrip(store: QdrantStore) -> None:
    point_id = str(uuid.uuid4())
    store.upsert([ChunkPoint(id=point_id, vector=[1.0, 0.0, 0.0], payload=_payload("起始玩家为庄家"))])

    hits = store.query([1.0, 0.0, 0.0], game_id="test-game", limit=5)
    assert len(hits) == 1
    assert hits[0].id == point_id
    assert hits[0].payload["text"] == "起始玩家为庄家"
    assert hits[0].score > 0.9

    assert store.query([1.0, 0.0, 0.0], game_id="other-game", limit=5) == []

    store.delete_by_source("abc.pdf")
    assert store.count() == 0


def test_delete_by_game_checksum_only_removes_target(store: QdrantStore) -> None:
    store.upsert(
        [
            ChunkPoint(id=str(uuid.uuid4()), vector=[1.0, 0.0, 0.0], payload=_payload("甲")),
            ChunkPoint(id=str(uuid.uuid4()), vector=[1.0, 0.0, 0.0], payload=_payload("甲扩展")),
            ChunkPoint(
                id=str(uuid.uuid4()),
                vector=[1.0, 0.0, 0.0],
                payload=_payload("乙", game_id="other-game"),
            ),
        ]
    )
    # 第二个切块属于同游戏的另一份资料
    store.upsert(
        [
            ChunkPoint(
                id=str(uuid.uuid4()),
                vector=[1.0, 0.0, 0.0],
                payload={**_payload("甲的另一份"), "checksum": "def"},
            )
        ]
    )

    store.delete_by_game_checksum("test-game", "abc")

    assert store.count() == 2
    assert store.count_matching(game_id="test-game") == 1
    assert store.count_matching(game_id="test-game", checksum="def") == 1
    assert store.count_matching(game_id="other-game") == 1


def test_query_excludes_low_quality_chunks(store: QdrantStore) -> None:
    store.upsert(
        [
            ChunkPoint(
                id=str(uuid.uuid4()),
                vector=[1.0, 0.0, 0.0],
                payload={**_payload("正常甲"), "low_quality": False},
            ),
            ChunkPoint(
                id=str(uuid.uuid4()),
                vector=[1.0, 0.0, 0.0],
                payload={**_payload("正常乙"), "low_quality": False},
            ),
            ChunkPoint(
                id=str(uuid.uuid4()),
                vector=[1.0, 0.0, 0.0],
                payload={**_payload("圖註噪聲"), "low_quality": True},
            ),
        ]
    )

    hits = store.query([1.0, 0.0, 0.0], game_id="test-game", limit=3)
    assert {hit.payload["text"] for hit in hits} == {"正常甲", "正常乙"}
    assert len(store.query([1.0, 0.0, 0.0], game_id="test-game", limit=2)) == 2


def test_query_keeps_chunks_without_flag(store: QdrantStore) -> None:
    store.upsert(
        [ChunkPoint(id=str(uuid.uuid4()), vector=[1.0, 0.0, 0.0], payload=_payload("既有切块"))]
    )

    hits = store.query([1.0, 0.0, 0.0], game_id="test-game", limit=5)
    assert [hit.payload["text"] for hit in hits] == ["既有切块"]


def test_query_falls_back_to_low_quality_when_all_low_quality(store: QdrantStore) -> None:
    store.upsert(
        [
            ChunkPoint(
                id=str(uuid.uuid4()),
                vector=[1.0, 0.0, 0.0],
                payload={**_payload("噪聲甲"), "low_quality": True},
            ),
            ChunkPoint(
                id=str(uuid.uuid4()),
                vector=[1.0, 0.0, 0.0],
                payload={**_payload("噪聲乙"), "low_quality": True},
            ),
            ChunkPoint(
                id=str(uuid.uuid4()),
                vector=[1.0, 0.0, 0.0],
                payload=_payload("其他游戏正文", game_id="game-b"),
            ),
        ]
    )

    hits = store.query([1.0, 0.0, 0.0], game_id="test-game", limit=5)
    assert {hit.payload["text"] for hit in hits} == {"噪聲甲", "噪聲乙"}
    assert all(hit.payload["game_id"] == "test-game" for hit in hits)


def test_scroll_chunks_returns_texts_and_flags(store: QdrantStore) -> None:
    normal_id = str(uuid.uuid4())
    low_id = str(uuid.uuid4())
    store.upsert(
        [
            ChunkPoint(
                id=normal_id,
                vector=[1.0, 0.0, 0.0],
                payload={**_payload("正常甲"), "low_quality": False},
            ),
            ChunkPoint(
                id=low_id,
                vector=[1.0, 0.0, 0.0],
                payload={**_payload("圖註噪聲"), "low_quality": True},
            ),
        ]
    )

    rows = {row["id"]: row for row in store.scroll_chunks("test-game")}
    assert set(rows) == {normal_id, low_id}
    assert rows[normal_id]["text"] == "正常甲"
    assert rows[normal_id]["low_quality"] is False
    assert rows[low_id]["low_quality"] is True
    assert rows[normal_id]["checksum"] == "abc"
    assert rows[normal_id]["section_path"] == "第一章 > 1.1 设置"
    assert rows[low_id]["section_path"] == "第一章 > 1.1 设置"


def test_scroll_chunks_filters_by_game(store: QdrantStore) -> None:
    store.upsert(
        [
            ChunkPoint(
                id=str(uuid.uuid4()), vector=[1.0, 0.0, 0.0], payload=_payload("甲", game_id="game-a")
            ),
            ChunkPoint(
                id=str(uuid.uuid4()), vector=[1.0, 0.0, 0.0], payload=_payload("乙", game_id="game-b")
            ),
        ]
    )

    assert [row["text"] for row in store.scroll_chunks("game-a")] == ["甲"]
    assert [row["text"] for row in store.scroll_chunks("game-b")] == ["乙"]
    # 不带 game_id 时读全库，评测用它列出库内实际存在的 game_id
    assert {row["game_id"] for row in store.scroll_chunks(None)} == {"game-a", "game-b"}


def test_query_exclusion_keeps_game_isolation(store: QdrantStore) -> None:
    store.upsert(
        [
            ChunkPoint(
                id=str(uuid.uuid4()),
                vector=[1.0, 0.0, 0.0],
                payload={**_payload("甲游戏噪声", game_id="game-a"), "low_quality": True},
            ),
            ChunkPoint(
                id=str(uuid.uuid4()),
                vector=[1.0, 0.0, 0.0],
                payload={**_payload("甲游戏正文", game_id="game-a"), "low_quality": False},
            ),
            ChunkPoint(
                id=str(uuid.uuid4()),
                vector=[1.0, 0.0, 0.0],
                payload={**_payload("乙游戏正文", game_id="game-b"), "low_quality": False},
            ),
        ]
    )

    hits_a = store.query([1.0, 0.0, 0.0], game_id="game-a", limit=5)
    assert [hit.payload["text"] for hit in hits_a] == ["甲游戏正文"]
    hits_b = store.query([1.0, 0.0, 0.0], game_id="game-b", limit=5)
    assert [hit.payload["text"] for hit in hits_b] == ["乙游戏正文"]
