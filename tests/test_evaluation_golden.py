"""黄金集加载校验与证据锚点核对测试。"""

from __future__ import annotations

import json
from pathlib import Path

import pytest

from app.evaluation.golden import GoldenSetError, check_anchors, load_golden_set


def _answerable(item_id: str = "q01", **overrides) -> dict:
    item = {
        "id": item_id,
        "question": "2 位玩家时放置几个工厂展示板块？",
        "question_type": "count",
        "should_refuse": False,
        "evidence_anchors": ["放置 5 個工廠展示板塊"],
        "key_points": ["5 个"],
    }
    item.update(overrides)
    return item


def _refusal(item_id: str = "q90") -> dict:
    return {
        "id": item_id,
        "question": "这款桌游的电子版在哪里购买？",
        "question_type": "refusal",
        "should_refuse": True,
        "evidence_anchors": [],
        "key_points": [],
    }


def _write(path: Path, items: list[dict]) -> Path:
    payload = {
        "schema_version": 1,
        "game_id": "game-1",
        "game_name": "測試遊戲",
        "items": items,
    }
    path.write_text(json.dumps(payload, ensure_ascii=False), encoding="utf-8")
    return path


def _scroll(chunk_id: str, text: str, low_quality: bool = False) -> dict:
    return {
        "id": chunk_id,
        "text": text,
        "low_quality": low_quality,
        "checksum": "abc",
        "game_id": "game-1",
    }


def test_load_valid_golden_set(tmp_path: Path) -> None:
    path = _write(
        tmp_path / "golden.json",
        [_answerable("q01"), _answerable("q02", question_type="fact"), _refusal()],
    )

    golden = load_golden_set(path)

    assert golden.item_count == 3
    assert golden.answerable == 2
    assert golden.refusal == 1
    assert [item.id for item in golden.items] == ["q01", "q02", "q90"]
    assert golden.schema_version == 1
    assert golden.checksum.startswith("sha256:")


def test_missing_evidence_anchors_rejected(tmp_path: Path) -> None:
    path = _write(tmp_path / "golden.json", [_answerable("q07", evidence_anchors=[])])

    with pytest.raises(GoldenSetError) as excinfo:
        load_golden_set(path)

    assert "q07" in str(excinfo.value)


def test_refusal_item_with_evidence_rejected(tmp_path: Path) -> None:
    item = {**_refusal("q90"), "evidence_anchors": ["某段規則"]}
    path = _write(tmp_path / "golden.json", [_answerable("q01"), item])

    with pytest.raises(GoldenSetError) as excinfo:
        load_golden_set(path)

    message = str(excinfo.value)
    assert "q90" in message
    assert "证据" in message


def test_unknown_question_type_rejected(tmp_path: Path) -> None:
    path = _write(tmp_path / "golden.json", [_answerable("q01", question_type="chit_chat")])

    with pytest.raises(GoldenSetError) as excinfo:
        load_golden_set(path)

    message = str(excinfo.value)
    assert "q01" in message
    assert "procedure" in message


def test_duplicate_item_id_rejected(tmp_path: Path) -> None:
    path = _write(tmp_path / "golden.json", [_answerable("q01"), _answerable("q01")])

    with pytest.raises(GoldenSetError) as excinfo:
        load_golden_set(path)

    assert "q01" in str(excinfo.value)


def test_checksum_is_content_sensitive(tmp_path: Path) -> None:
    path = _write(tmp_path / "golden.json", [_answerable("q01")])

    first = load_golden_set(path).checksum
    second = load_golden_set(path).checksum
    assert first == second

    _write(path, [_answerable("q01", key_points=["5 个工厂展示板块"])])
    assert load_golden_set(path).checksum != first


def test_anchor_match_ignores_width_whitespace_and_case(tmp_path: Path) -> None:
    path = _write(
        tmp_path / "golden.json",
        [_answerable("q01", evidence_anchors=["ABC 磁磚計分"])],
    )
    golden = load_golden_set(path)

    check = check_anchors(golden, [_scroll("c1", "ａｂｃ　磁磚計分。")])

    assert check.unmatched == ()
    assert check.duplicates == ()


def test_unmatched_anchors_reported(tmp_path: Path) -> None:
    path = _write(
        tmp_path / "golden.json",
        [_answerable("q01", evidence_anchors=["根本沒有的句子"]), _refusal()],
    )
    golden = load_golden_set(path)

    check = check_anchors(golden, [_scroll("c1", "無關正文")])

    assert check.unmatched == (("q01", "根本沒有的句子"),)
    assert check.unmatched_item_ids == ("q01",)


def test_duplicate_anchor_matches_warn(tmp_path: Path) -> None:
    path = _write(tmp_path / "golden.json", [_answerable("q01", evidence_anchors=["共用句子"])])
    golden = load_golden_set(path)

    check = check_anchors(
        golden,
        [_scroll("c1", "前文共用句子"), _scroll("c2", "共用句子後文")],
    )

    assert check.unmatched == ()
    assert check.duplicates == (("q01", "共用句子"),)
